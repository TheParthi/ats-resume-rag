"""10I: job "still open?" check — SSRF guard with DNS pinning (no network: DNS and sockets are faked or local)."""
import http.server
import ipaddress
import socket
import threading

import pytest

from app import job_recommend as jr

PUBLIC = "93.184.216.34"


def _dns(answers):
    """Fake getaddrinfo: each call pops the next answer list (simulates a rebinding DNS server)."""
    calls = []

    def fake(host, port, *a, **k):
        try:                                   # an IP literal resolves to itself, as the real resolver does
            return [(socket.AF_INET6 if ":" in host else socket.AF_INET, 1, 6, "", (str(ipaddress.ip_address(host)), 0))]
        except ValueError:
            pass
        calls.append(host)
        ips = answers.pop(0) if len(answers) > 1 else answers[0]
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, 1, 6, "", (ip, 0)) for ip in ips]
    return fake, calls


class FakeResp:
    def __init__(self, status, headers=None, body=b""):
        self.status, self.headers, self._body = status, headers or {}, body

    def stream(self, n):
        yield self._body

    def release_conn(self):
        pass


class FakePool:
    def close(self):
        pass


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "172.16.1.1", "192.168.1.1", "169.254.169.254", "100.64.0.1",
                                "0.0.0.0", "224.0.0.1", "240.0.0.1", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1",
                                "::ffff:169.254.169.254", "64:ff9b::a9fe:a9fe", "2002:7f00:1::1", "::"])
def test_private_and_hidden_internal_addresses_are_refused(ip):
    assert jr._ip_refused(ipaddress.ip_address(ip))


@pytest.mark.parametrize("ip", [PUBLIC, "8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8"])
def test_public_addresses_are_allowed(ip):
    assert not jr._ip_refused(ipaddress.ip_address(ip))


def test_any_private_answer_refuses_the_host(monkeypatch):
    fake, _ = _dns([[PUBLIC, "127.0.0.1"]])
    monkeypatch.setattr(jr.socket, "getaddrinfo", fake)
    assert jr._http_check("https://jobs.example.com/1") == ("unknown", "private or local address refused")


@pytest.mark.parametrize("url,why", [
    ("http://localhost/x", "private or local address refused"),
    ("http://metadata.google.internal/x", "private or local address refused"),
    ("http://printer.local/x", "private or local address refused"),
    ("http://user:pw@jobs.example.com/x", "URLs with a user name or password are not checked"),
    ("http://jobs.example.com:6379/x", "unusual port refused"),
    ("http://jobs.example.com:99999/x", "invalid port"),
    ("ftp://jobs.example.com/x", "only http(s) URLs are checked"),
    ("file:///etc/passwd", "only http(s) URLs are checked"),
    ("javascript:alert(1)", "only http(s) URLs are checked"),
])
def test_unusual_urls_are_refused_before_any_connection(monkeypatch, url, why):
    monkeypatch.setattr(jr, "_pinned_get", lambda *a: pytest.fail("must not connect"))
    monkeypatch.setattr(jr.socket, "getaddrinfo", _dns([[PUBLIC]])[0])
    assert jr._http_check(url) == ("unknown", why)


@pytest.mark.parametrize("literal", ["http://2130706433/", "http://0x7f.0.0.1/", "http://127.1/", "http://[::1]/",
                                     "http://[::ffff:7f00:1]/"])
def test_odd_ip_spellings_resolve_to_loopback_and_are_refused(literal):
    # real getaddrinfo on numeric forms only: no DNS lookup leaves the machine
    assert jr._http_check(literal)[0] == "unknown"


def test_dns_rebinding_connects_only_to_the_checked_address(monkeypatch):
    fake, calls = _dns([[PUBLIC], ["127.0.0.1"]])          # first answer public, any later answer private
    monkeypatch.setattr(jr.socket, "getaddrinfo", fake)
    used = []
    monkeypatch.setattr(jr, "_pinned_get", lambda url, ip: (used.append(ip), (FakePool(), FakeResp(200, body=b"ok")))[1])
    assert jr._http_check("https://jobs.example.com/1") == ("open", "HTTP 200")
    assert used == [PUBLIC] and calls == ["jobs.example.com"]   # one lookup, and the connection went to that answer


def test_redirect_to_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(jr.socket, "getaddrinfo",
                        lambda h, *a, **k: [(socket.AF_INET, 1, 6, "", ("127.0.0.1" if h == "evil.example" else PUBLIC, 0))])
    hops = iter([FakeResp(302, {"Location": "http://evil.example/admin"})])
    monkeypatch.setattr(jr, "_pinned_get", lambda url, ip: (FakePool(), next(hops)))
    assert jr._http_check("https://jobs.example.com/1") == ("unknown", "private or local address refused")


def test_redirect_to_ip_literal_and_scheme_change_are_refused(monkeypatch):
    monkeypatch.setattr(jr.socket, "getaddrinfo", _dns([[PUBLIC]])[0])
    for loc, want in (("http://169.254.169.254/latest/meta-data", "private or local address refused"),
                      ("file:///etc/passwd", "only http(s) URLs are checked")):
        monkeypatch.setattr(jr, "_pinned_get", lambda url, ip, loc=loc: (FakePool(), FakeResp(301, {"Location": loc})))
        assert jr._http_check("https://jobs.example.com/1") == ("unknown", want)


def test_redirect_loop_stops(monkeypatch):
    monkeypatch.setattr(jr.socket, "getaddrinfo", _dns([[PUBLIC]])[0])
    monkeypatch.setattr(jr, "_pinned_get", lambda url, ip: (FakePool(), FakeResp(302, {"Location": "/again"})))
    assert jr._http_check("https://jobs.example.com/1") == ("unknown", "too many redirects")


def test_legitimate_results_are_kept(monkeypatch):
    monkeypatch.setattr(jr.socket, "getaddrinfo", _dns([[PUBLIC]])[0])
    for resp, want in ((FakeResp(404), ("closed", "HTTP 404")),
                       (FakeResp(200, body=b"Sorry, this position has been filled."), ("closed", 'page says "position has been filled"')),
                       (FakeResp(200, body=b"Apply now"), ("open", "HTTP 200")),
                       (FakeResp(503), ("unknown", "HTTP 503"))):
        monkeypatch.setattr(jr, "_pinned_get", lambda url, ip, resp=resp: (FakePool(), resp))
        assert jr._http_check("https://jobs.example.com/1") == want


def test_pinned_connection_really_goes_to_the_checked_ip_with_the_real_host_header(monkeypatch):
    """End to end over a real socket on this machine: the name 'jobs.example.com' never resolves; the request is
    sent to the pinned address and carries the original Host header and path."""
    seen = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen["host"], seen["path"] = self.headers["Host"], self.path
            self.send_response(200); self.end_headers(); self.wfile.write(b"Apply now")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.handle_request, daemon=True).start()
    pool, r = jr._pinned_get(f"http://jobs.example.com:{port}/careers/42?x=1", "127.0.0.1")
    try:
        assert r.status == 200 and b"Apply" in r.read()
    finally:
        r.release_conn(); pool.close(); srv.server_close()
    assert seen == {"host": f"jobs.example.com:{port}", "path": "/careers/42?x=1"}
