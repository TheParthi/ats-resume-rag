// /terms, /privacy, /refunds, /contact, /pricing-terms: the policy pages.
// The text describes how Landed actually works (backend/app/saas and the SaaS docs). Anything only the owner
// can know (legal name, address, GSTIN, jurisdiction, contacts, dates) is a visible placeholder, and every
// page says it is a draft until the owner and a lawyer have reviewed it.
import { useEffect, type ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { PageHeader } from "../components/common";
import { useAuth } from "../auth/AuthContext";
import "./legal.css";

export type LegalPage = "terms" | "privacy" | "refunds" | "pricing-terms" | "contact";

const PAGES: { key: LegalPage; path: string; title: string; nav: string }[] = [
  { key: "terms", path: "/terms", title: "Terms of service", nav: "Terms of service" },
  { key: "privacy", path: "/privacy", title: "Privacy policy", nav: "Privacy policy" },
  { key: "pricing-terms", path: "/pricing-terms", title: "Pricing & subscription terms", nav: "Pricing & subscription terms" },
  { key: "refunds", path: "/refunds", title: "Refund & cancellation policy", nav: "Refund & cancellation" },
  { key: "contact", path: "/contact", title: "Contact & support", nav: "Contact & support" },
];

/** Something only the owner can supply. Rendered as-is so it can't be mistaken for a real value. */
function Tbd({ children }: { children: string }) {
  return <mark className="lg-tbd">[OWNER TO CONFIRM: {children}]</mark>;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="lg-sec">
      <h2>{title}</h2>
      {children}
    </section>
  );
}

type BizField = "legal_name" | "address" | "support_email" | "support_phone";

/** A business detail the owner entered in /admin → System → Business; a placeholder until they do. */
function Biz({ field, missing }: { field: BizField; missing: string }) {
  const value = useAuth().config?.business?.[field]?.trim();
  if (!value) return <Tbd>{missing}</Tbd>;
  if (field === "support_email") return <a href={`mailto:${value}`}>{value}</a>;
  return <>{value}</>;
}

const Business = () => <Biz field="legal_name" missing="registered business name" />;
const Support = () => (
  <>
    <Link to="/contact">Contact &amp; support</Link> (<Biz field="support_email" missing="support email" />)
  </>
);

function Terms() {
  return (
    <>
      <Section title="Who runs Landed">
        <p>
          Landed is run by <Business />, <Biz field="address" missing="registered address" />. In these terms "we" means them and "you" means anyone who uses
          the site, with or without an account.
        </p>
      </Section>
      <Section title="What Landed does">
        <p>
          Landed checks how an applicant tracking system (ATS) reads a resume, compares a resume with a job description, helps
          build and export resumes, searches job listings, and offers AI tools: resume optimisation, cover letters, interview
          preparation and AI job insights.
        </p>
        <p>
          Scores and AI-written text are suggestions. They can contain mistakes, so read everything before you use it. Landed
          doesn't promise that you'll be shortlisted, interviewed or hired.
        </p>
      </Section>
      <Section title="Accounts">
        <ul>
          <li>You can use parts of Landed without an account, within the guest allowance.</li>
          <li>Accounts are created only by signing in with Google. There are no Landed passwords.</li>
          <li>
            You can sign out on every device, or delete your account, from the <Link to="/account">Account</Link> page. The{" "}
            <Link to="/privacy">Privacy policy</Link> explains what deleting removes and what is kept.
          </li>
          <li>
            We can suspend an account that misuses the service, for example by automating requests or trying to get around the
            limits.
          </li>
        </ul>
      </Section>
      <Section title="Free use and limits">
        <p>
          Free use is limited per feature. We set the limits and can change them; the current ones and when each resets are shown
          on your <Link to="/account">Account</Link> page. Visitors who aren't signed in are counted per browser or per network. We can switch a feature off for a while, for example during maintenance or a provider outage.
        </p>
      </Section>
      <Section title="Paid plans">
        <p>
          Paid plans are one-time, prepaid payments for a fixed number of days and never renew by themselves. The details are in
          the <Link to="/pricing-terms">Pricing &amp; subscription terms</Link> and the{" "}
          <Link to="/refunds">Refund &amp; cancellation policy</Link>.
        </p>
      </Section>
      <Section title="Your content">
        <p>
          Your resume stays yours. Only upload resumes and job descriptions you're allowed to use. To give you results, Landed
          processes what you upload and, when you use an AI tool, sends the relevant text to an AI provider, as described in the{" "}
          <Link to="/privacy">Privacy policy</Link>.
        </p>
      </Section>
      <Section title="Job listings">
        <p>
          Job listings come from outside job boards and search services. We don't write or check them, and applying happens on the
          employer's or job board's own site.
        </p>
      </Section>
      <Section title="Liability">
        <p>
          <Tbd>limitation of liability and warranty wording, from your lawyer</Tbd>
        </p>
      </Section>
      <Section title="Governing law">
        <p>
          <Tbd>governing law and courts with jurisdiction</Tbd>
        </p>
      </Section>
      <Section title="Changes to these terms">
        <p>
          When these terms change, the date at the top changes too. Questions: <Support />.
        </p>
      </Section>
    </>
  );
}

function Privacy() {
  return (
    <>
      <Section title="Who is responsible">
        <p>
          <Business />, <Biz field="address" missing="registered address" />, decides how your personal data is used on Landed. Contact: <Support />.
        </p>
      </Section>
      <Section title="When you sign in with Google">
        <p>Google sends Landed your name, email address, profile picture and your Google account id. Nothing else is requested.</p>
      </Section>
      <Section title="What Landed keeps about your use">
        <ul>
          <li>How many times you've used each counted feature, and when, so your allowance can be applied.</li>
          <li>
            Product events, such as an analysis started or finished, a limit reached or a checkout started. These hold the event, the
            time and your account, never resume text, file names, job descriptions or contact details.
          </li>
          <li>When you signed in and the days you used the site.</li>
          <li>Your network (IP) address, only as a one-way keyed code, used for limits and security.</li>
        </ul>
      </Section>
      <Section title="Your resume">
        <p>
          When you upload a resume, the server reads it to give you results and sends them back. The server doesn't store your
          resume text. Resumes and builder versions are kept in your own browser's storage on that device.
        </p>
        <p>
          When you use an AI feature (such as optimisation, cover letters, interview preparation, AI scoring or AI job insights),
          the resume text and job description it needs are sent to an AI provider to produce the result: Groq, or Google Gemini.
          Those providers handle it under their own terms.
        </p>
        <p>Job searches send your search terms to the job listing services that supply the results.</p>
      </Section>
      <Section title="Payments">
        <p>
          Payments are made through Razorpay. Your card, UPI or bank details go straight to Razorpay and never reach Landed's
          server. Landed keeps the plan, amount, status and Razorpay's order and payment references, and issues a receipt or tax
          invoice showing your name, email address and, if you gave it, your billing state.
        </p>
      </Section>
      <Section title="Cookies">
        <ul>
          <li>
            <strong>Sign-in cookies</strong> keep you signed in and protect forms from being sent by other sites.
          </li>
          <li>
            <strong>landed_guest</strong>: if you use a counted feature without signing in, the site sets a random, signed id in
            this cookie to count your free use in this browser. There is no fingerprinting.
          </li>
        </ul>
      </Section>
      <Section title="Deleting your account">
        <p>
          You can delete your account on the <Link to="/account">Account</Link> page. It removes your name, email address, picture
          and the link to your Google account, signs you out everywhere and ends any current plan.
        </p>
        <p>
          Payment records are kept for accounting, and receipts or invoices already issued keep the name and email printed on them.
          Usage counts are kept under a one-way code, so signing up again doesn't restart the free allowance.
        </p>
      </Section>
      <Section title="How long data is kept">
        <p>
          <Tbd>retention periods for account, usage and payment records</Tbd>
        </p>
      </Section>
      <Section title="Your rights and complaints">
        <p>
          To ask about, correct or delete your data, contact <Support />. Grievance officer: <Tbd>grievance officer name and contact</Tbd>.
        </p>
      </Section>
    </>
  );
}

function PricingTerms() {
  return (
    <>
      <Section title="Plans are prepaid">
        <ul>
          <li>
            Each plan is a single payment for the number of days shown on the <Link to="/pricing">Plans</Link> page.
          </li>
          <li>There is no subscription and nothing renews or charges you automatically. When the days run out, you're back on Free.</li>
          <li>Prices are shown in the plan's currency before you pay, and are set by us.</li>
        </ul>
      </Section>
      <Section title="When a plan starts">
        <p>
          A plan starts only after Razorpay confirms the payment to Landed. If you close the payment window early but money did
          leave your account, the plan starts by itself once the payment is confirmed.
        </p>
        <ul>
          <li>Buying the plan you already have adds its days after your current plan ends.</li>
          <li>
            Buying a different plan starts it straight away and ends the current one at that moment. The current plan's unused days
            aren't carried over.
          </li>
        </ul>
      </Section>
      <Section title="What a plan includes">
        <p>
          A plan sets new limits for the features it lists, for the length of the plan. Every other feature stays on the Free
          allowance. The Plans page shows each plan next to Free.
        </p>
      </Section>
      <Section title="Tax and receipts">
        <p>
          Every confirmed payment gets a receipt, or a GST tax invoice once the seller issues them, which you can download from your{" "}
          <Link to="/account">Account</Link> page. Seller GSTIN: <Tbd>GSTIN, if registered</Tbd>.
        </p>
      </Section>
      <Section title="Changes">
        <p>
          We can change prices and plans. A change applies to purchases made after it and doesn't change what you've already paid.
          We can end a plan early if the account is suspended for misuse.
        </p>
      </Section>
      <Section title="Refunds">
        <p>
          See the <Link to="/refunds">Refund &amp; cancellation policy</Link>.
        </p>
      </Section>
    </>
  );
}

function Refunds() {
  return (
    <>
      <Section title="Cancelling">
        <p>
          Plans don't renew, so there's nothing to cancel to stop future charges: a plan simply ends after its days. Deleting your
          account ends a current plan at once and doesn't refund it.
        </p>
      </Section>
      <Section title="Asking for a refund">
        <p>
          Refunds are decided case by case by <Business />. To ask for one, contact <Support /> with the email address of your
          account and the receipt number or Razorpay payment reference from your receipt.
        </p>
        <p>We'll never ask for your card number, UPI PIN or a one-time password.</p>
      </Section>
      <Section title="If a refund is approved">
        <ul>
          <li>It's sent through Razorpay to the way you paid. When it reaches you depends on Razorpay and your bank.</li>
          <li>A full refund ends the plan it paid for. A partial refund may or may not end it; we'll tell you which.</li>
        </ul>
      </Section>
      <Section title="Payments that didn't go through">
        <p>
          If a payment failed, nothing is charged. If money left your account but the plan didn't start, wait a few minutes for the
          bank to confirm it, then contact <Support /> if it still hasn't started.
        </p>
      </Section>
    </>
  );
}

function Contact() {
  return (
    <>
      <Section title="Support">
        <dl className="lg-contact">
          <div>
            <dt>Email</dt>
            <dd>
              <Biz field="support_email" missing="support email" />
            </dd>
          </div>
          <div>
            <dt>Phone</dt>
            <dd>
              <Biz field="support_phone" missing="support phone, or remove this line" />
            </dd>
          </div>
          <div>
            <dt>Business</dt>
            <dd>
              <Business />
            </dd>
          </div>
          <div>
            <dt>Address</dt>
            <dd>
              <Biz field="address" missing="registered address" />
            </dd>
          </div>
          <div>
            <dt>Grievance officer</dt>
            <dd>
              <Tbd>grievance officer name and contact</Tbd>
            </dd>
          </div>
        </dl>
      </Section>
      <Section title="To help us answer quickly">
        <ul>
          <li>Write from, or mention, the email address of your Landed account.</li>
          <li>For payments, include the receipt number or the Razorpay payment reference.</li>
          <li>We'll never ask for your card number, UPI PIN or a one-time password.</li>
        </ul>
      </Section>
      <Section title="Things you can do yourself">
        <ul>
          <li>
            See your allowances, plan, payments and receipts on the <Link to="/account">Account</Link> page.
          </li>
          <li>Sign out on every device, or delete your account, from the same page.</li>
        </ul>
      </Section>
    </>
  );
}

const BODY: Record<LegalPage, () => ReactNode> = {
  terms: Terms,
  privacy: Privacy,
  "pricing-terms": PricingTerms,
  refunds: Refunds,
  contact: Contact,
};

export default function Legal({ page }: { page: LegalPage }) {
  const meta = PAGES.find((p) => p.key === page)!;
  const Body = BODY[page];
  useEffect(() => {
    const before = document.title;
    document.title = `${meta.title} | Landed`;
    return () => {
      document.title = before;
    };
  }, [meta.title]);

  return (
    <div className="lg-page">
      <PageHeader title={meta.title} />
      <div className="lg-draft" role="note">
        <strong>Draft — pending owner/legal review.</strong> This page describes how Landed works today, but it hasn't been reviewed
        by a lawyer yet. Items in brackets are still to be filled in by the owner.
      </div>
      <div className="lg-layout">
        <nav className="lg-nav" aria-label="Policies">
          {PAGES.map((p) => (
            <NavLink key={p.key} to={p.path} className={({ isActive }) => (isActive ? "active" : "")}>
              {p.nav}
            </NavLink>
          ))}
        </nav>
        <article className="lg-body">
          <p className="lg-date">
            Last updated: <Tbd>effective date</Tbd>
          </p>
          <Body />
        </article>
      </div>
    </div>
  );
}
