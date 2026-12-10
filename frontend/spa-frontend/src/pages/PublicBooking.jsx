import React, { useEffect, useState } from "react";
import { Link, Navigate, useLocation, useParams, useSearchParams } from "react-router-dom";
import { createBooking, getServices, login, register, setAuthToken } from "../api/api";
import BookingSlots from "../components/BookingSlots";
import { bookingLink, departmentEntries, departments } from "../departments";
import { formatMoney, useBusiness } from "../context/BusinessContext";
import "./PublicBooking.css";

export default function PublicBooking({ setToken }) {
  const { department = "spa" } = useParams();
  const location = useLocation();
  if (!Object.hasOwn(departments, department)) return <Navigate to="/book" replace/>;
  return <DepartmentBooking key={location.pathname + location.search} department={department} setToken={setToken}/>;
}

function DepartmentBooking({ department, setToken }) {
  const { business } = useBusiness();
  const [params] = useSearchParams();
  const requestedService = params.get("service") || "";
  const info = departments[department];
  const [services, setServices] = useState(null);
  const [serviceId, setServiceId] = useState(requestedService);
  const [slot, setSlot] = useState(null);
  const [notes, setNotes] = useState("");
  const [phone, setPhone] = useState("");
  const [account, setAccount] = useState({ username: "", password: "", first_name: "", last_name: "", email: "" });
  const [authMode, setAuthMode] = useState("register");
  const [booking, setBooking] = useState(null);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const isSignedIn = Boolean(localStorage.getItem("token"));
  const catalogue = services?.filter(service => service.department === department) || [];
  const chosen = catalogue.find(service => String(service.id) === serviceId);
  const linkedService = services?.find(service => String(service.id) === requestedService);

  useEffect(() => {
    let current = true;
    getServices(requestedService ? undefined : department)
      .then(({ data }) => { if (current) setServices(data); })
      .catch(() => { if (current) { setServices([]); setError("We couldn’t load the service menu. Please refresh to try again."); } });
    return () => { current = false; };
  }, [department, requestedService]);

  if (linkedService && linkedService.department !== department) {
    return <Navigate to={bookingLink(linkedService.department, linkedService.id)} replace/>;
  }

  const updateAccount = event => setAccount({ ...account, [event.target.name]: event.target.value });
  const submit = async event => {
    event.preventDefault();
    if (!chosen || !slot) return;
    setSubmitting(true);
    setError("");
    try {
      if (!localStorage.getItem("token")) {
        if (authMode === "register") {
          await register({ ...account, phone });
          setAuthMode("login");
        }
        const { data } = await login(account.username, account.password);
        localStorage.setItem("token", data.access);
        localStorage.setItem("refreshToken", data.refresh);
        setAuthToken(data.access);
        setToken(data.access);
      }
      const { data } = await createBooking({
        service: chosen.id, ...slot, notes, whatsapp_phone: phone, whatsapp_reminder: Boolean(phone),
      });
      setBooking(data);
    } catch (requestError) {
      const data = requestError.response?.data;
      setError(data && typeof data === "object" ? Object.values(data).flat().join(" ") : "The booking could not be completed.");
    } finally {
      setSubmitting(false);
    }
  };

  return <main className={`public-booking department-${department}`}>
    <header className="public-nav">
      <Link to="/book" className="public-brand"><span aria-hidden="true">♢</span><div><b>{business.name}</b><small>{business.tagline}</small></div></Link>
      <Link to={isSignedIn ? "/dashboard/bookings" : "/login"}>{isSignedIn ? "My appointments" : "Sign in"}</Link>
    </header>
    <nav className="department-nav" aria-label="Departments">
      {departmentEntries.map(([id, item]) => <Link aria-current={id === department ? "page" : undefined}
        key={id} to={bookingLink(id)}>{item.label}</Link>)}
    </nav>
    {booking ? <section className="booking-success">
      <h1>Appointment requested</h1>
      <p>{booking.service_name} with {booking.therapist_name} on {booking.date} at {booking.time.slice(0, 5)}.</p>
      <p>Reception will confirm your appointment.</p>
      <Link className="public-primary" to={`/dashboard/payments?booking=${booking.id}`}>View payment options</Link>
      <Link to="/dashboard/bookings">Open my appointments</Link>
    </section> : <>
      <section className="public-booking-hero">
        <div><span className="eyebrow">{info.label}</span><h1>{info.title}</h1><p>{info.description}</p>
          <a className="department-cta" href="#service-menu">Browse services <span aria-hidden="true">↓</span></a>
        </div>
      </section>
      <form id="service-menu" className="public-booking-form" onSubmit={submit}>
        <section className="public-form-card">
          <h2>{info.menu}</h2>
          {!services && <p role="status">Loading services…</p>}
          {services && !catalogue.length && !error && <p>Online bookings for this department are coming soon.</p>}
          <div className="public-services">
            {catalogue.map(service => <label className={chosen?.id === service.id ? "selected" : ""} key={service.id}>
              <input type="radio" name="service" value={service.id} checked={chosen?.id === service.id}
                onChange={event => { setServiceId(event.target.value); setSlot(null); setError(""); }} required/>
              {service.image_url && <img src={service.image_url} alt="" loading="lazy"/>}
              <div><b>{service.name}</b><small>{service.duration} min · {formatMoney(service.price, business.currency)}</small>
                <p>{service.description}</p></div>
            </label>)}
          </div>
        </section>
        {chosen && <>
          <section className="public-form-card">
            <h2>Choose your appointment</h2>
            {chosen.preparation && <p className="booking-preparation">{chosen.preparation}</p>}
            <BookingSlots key={chosen.id} service={chosen.id} staffLabel={info.staff} manualTime={department === "spa"} onChange={setSlot}/>
            <div className="public-fields booking-notes">
              <label className="full">Appointment notes <span className="optional">Optional</span>
                <textarea placeholder={info.notes} value={notes} onChange={event => setNotes(event.target.value)}/>
              </label>
              <label className="full">WhatsApp reminders <span className="optional">Optional</span>
                <input type="tel" placeholder="+254 712 345 678" value={phone} onChange={event => setPhone(event.target.value)}/>
              </label>
            </div>
          </section>
          {!isSignedIn && <section className="public-form-card">
            <h2>{authMode === "register" ? "Your details" : "Welcome back"}</h2>
            <div className="account-switch">
              <button type="button" aria-pressed={authMode === "register"} className={authMode === "register" ? "active" : ""}
                onClick={() => setAuthMode("register")}>New customer</button>
              <button type="button" aria-pressed={authMode === "login"} className={authMode === "login" ? "active" : ""}
                onClick={() => setAuthMode("login")}>I have an account</button>
            </div>
            <div className="public-fields">
              {authMode === "register" && <>
                <label>First name<input name="first_name" autoComplete="given-name" value={account.first_name} onChange={updateAccount} required/></label>
                <label>Last name<input name="last_name" autoComplete="family-name" value={account.last_name} onChange={updateAccount} required/></label>
                <label className="full">Email<input name="email" autoComplete="email" type="email" value={account.email} onChange={updateAccount} required/></label>
              </>}
              <label>Username<input name="username" autoComplete="username" value={account.username} onChange={updateAccount} required/></label>
              <label>Password<input name="password" autoComplete={authMode === "register" ? "new-password" : "current-password"} type="password"
                minLength={authMode === "register" ? 8 : undefined} value={account.password} onChange={updateAccount} required/></label>
            </div>
          </section>}
          <section className="public-submit-card">
            <div><strong>{chosen.name} · {formatMoney(chosen.price, business.currency)}</strong>
              {Number(chosen.deposit_percent) > 0 && <p>Deposit option {formatMoney(Number(chosen.price) * chosen.deposit_percent / 100, business.currency)}{Number(business.tax_percent) > 0 ? " before tax" : ""}</p>}
              <p>{business.cancellation_policy}</p></div>
            {error && <p className="public-error" role="alert">{error}</p>}
            <button className="public-primary" disabled={submitting || !slot}>{submitting ? "Sending request…" : "Request appointment"}</button>
          </section>
        </>}
        {!chosen && error && <p className="public-error" role="alert">{error}</p>}
      </form>
    </>}
  </main>;
}
