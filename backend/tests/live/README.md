# Live integration checks (opt-in, never run by default or in CI)

These talk to the REAL Google and Razorpay **test-mode** services. They are skipped unless
`LANDED_LIVE_TESTS=1` is set, and the Razorpay ones also refuse to run unless the key id starts
with `rzp_test_`. Keys come from the environment / backend/.env and are never printed.

    cd backend
    set LANDED_LIVE_TESTS=1
    venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/live -s

Manual steps the tests can't do for you (a person must sign in / pay in a browser) are printed
by the tests themselves, with what to run next.
