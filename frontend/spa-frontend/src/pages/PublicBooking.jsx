import React, { useEffect, useState } from "react";
import { Link, Navigate, useLocation, useParams, useSearchParams } from "react-router-dom";
import { apiErrorMessage, createBooking, createVisit, getServices, login, register, setAuthToken } from "../api/api";
import BookingSlots from "../components/BookingSlots";
import BookingServicePhoto from "../components/BookingServicePhoto";
import { itemQuote, ServiceOptions } from "../components/ServiceOptions";
import { bookingLink, departmentEntries, departments } from "../departments";
import { formatMoney, useBusiness } from "../context/BusinessContext";
import "./PublicBooking.css";

const visitKey = "serenity-booking-visit";

function readVisit() {
  try {
    const items = JSON.parse(sessionStorage.getItem(visitKey));
    return Array.isArray(items) ? items : [];
  } catch {
    return [];
  }
}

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
  const [selection, setSelection] = useState([]);
  const [visit, setVisit] = useState(readVisit);
  const [notes, setNotes] = useState("");
  const [referencePhoto, setReferencePhoto] = useState("");
  const [phone, setPhone] = useState("");
  const [account, setAccount] = useState({ username: "", password: "", first_name: "", last_name: "", email: "" });
  const [authMode, setAuthMode] = useState("register");
  const [booking, setBooking] = useState(null);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const isSignedIn = Boolean(localStorage.getItem("token"));
  const catalogue = services?.filter(service => service.department === department) || [];
  const chosen = catalogue.find(service => String(service.id) === serviceId);
  const quote = chosen ? itemQuote(chosen, selection) : null;
  const currentItem = chosen && slot ? { ...slot, service: chosen.id, option_ids: selection, notes, reference_photo_url: department === "nails" ? referencePhoto.trim() : "" } : null;
  const visitTotal = visit.reduce((total, item) => total + item.total, 0) + (quote?.total || 0);
  const visitDeposit = visit.reduce((total, item) => total + item.deposit, 0) + (quote?.deposit || 0);
  const canSubmit = (Boolean(currentItem) || visit.length > 0) && (!chosen || Boolean(currentItem));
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
  const updateVisit = items => {
    setVisit(items);
    sessionStorage.setItem(visitKey, JSON.stringify(items));
  };

  const addToVisit = () => {
    if (!currentItem || visit.length >= 8) return;
    updateVisit([...visit, {
      payload: currentItem, name: chosen.name, total: quote.total, deposit: quote.deposit, duration: quote.duration,
    }]);
    setServiceId("");
    setSlot(null);
    setSelection([]);
    setNotes("");
    setReferencePhoto("");
    setError("");
  };

  const submit = async event => {
    event.preventDefault();
    if (!canSubmit || (visit.length >= 8 && currentItem)) return;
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
      const items = [...visit.map(item => item.payload), ...(currentItem ? [currentItem] : [])]
        .sort((left, right) => left.time.localeCompare(right.time));
      const reminder = { whatsapp_phone: phone, whatsapp_reminder: Boolean(phone && business.payment_methods?.whatsapp_automatic) };
      const { data } = items.length > 1
        ? await createVisit({ items: items.map((item, index) => index === 0 ? { ...item, ...reminder } : item) })
        : await createBooking({ ...items[0], ...reminder });
      setBooking(Array.isArray(data) ? data : [data]);
      updateVisit([]);
    } catch (requestError) {
      setError(apiErrorMessage(requestError, "The booking could not be completed."));
    } finally {
      setSubmitting(false);
    }
  };

  return <main className={`public-booking department-${department}${!booking && (chosen || visit.length) ? " has-mobile-summary" : ""}`}>
    <header className="public-nav">
      <Link to="/book" className="public-brand"><span aria-hidden="true">♢</span><div><b>{business.name}</b><small>{business.tagline}</small></div></Link>
      <Link to={isSignedIn ? "/dashboard/bookings" : "/login"}>{isSignedIn ? "My appointments" : "Sign in"}</Link>
    </header>
    <nav className="department-nav" aria-label="Departments">
      {departmentEntries.map(([id, item]) => <Link aria-current={id === department ? "page" : undefined}
        key={id} to={bookingLink(id)}>{item.label}</Link>)}
    </nav>
    {booking ? <section className="booking-success">
      <h1>{booking.length > 1 ? "Visit requested" : "Appointment requested"}</h1>
      {booking.map(item => <p key={item.id}>{item.service_name} with {item.therapist_name} on {item.date} at {item.time.slice(0, 5)}.</p>)}
      <p>Reception will confirm your appointment.</p>
      <Link className="public-primary" to={`/dashboard/payments?booking=${booking[0].checkout.booking}`}>View payment options</Link>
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
              <BookingServicePhoto service={service} department={department}/>
              <div className="public-service-details">
                <input type="radio" name="service" value={service.id} checked={chosen?.id === service.id}
                  onChange={event => { setServiceId(event.target.value); setSlot(null); setSelection([]); setError(""); }}/>
                <b>{service.name}</b>
                <small>{service.duration} min · {formatMoney(service.price, business.currency)}</small>
                <p>{service.description}</p>
              </div>
            </label>)}
          </div>
        </section>
        {visit.length > 0 && <section className="public-form-card">
          <h2>Your visit</h2>
          <ul className="visit-items">{visit.map((item, index) => <li key={`${item.payload.service}-${index}`}>
            <span><strong>{item.name}</strong> · {item.payload.date} at {item.payload.time} · {item.duration} min</span>
            <button type="button" onClick={() => { if (visit.length === 1) setSlot(null); updateVisit(visit.filter((_, position) => position !== index)); }}>Remove</button>
          </li>)}</ul>
          <p>Choose another service here or switch departments above to add to this visit.</p>
        </section>}
        {chosen && <section className="public-form-card" id="appointment-options">
            <h2>Choose your appointment</h2>
            {chosen.preparation && <p className="booking-preparation">{chosen.preparation}</p>}
            {chosen.stages?.length > 0 && <p className="booking-preparation">{chosen.stages.map(stage => `${stage.name} (${stage.minutes} min)`).join(" · ")}</p>}
            <ServiceOptions service={chosen} selection={selection} currency={business.currency} onChange={value => {
              setSelection(value);
              setSlot(null);
            }}/>
            <BookingSlots key={`${chosen.id}-${selection.join(",")}-${visit[0]?.payload.date || ""}`}
              service={chosen.id} staffLabel={info.staff} optionKeys={selection.join(",")}
              visitDate={visit[0]?.payload.date} onChange={setSlot}/>
            <div className="public-fields booking-notes">
              {department === "nails" && <label className="full">Nail reference photo (optional)
                <input type="url" maxLength={500} value={referencePhoto} onChange={event => setReferencePhoto(event.target.value)} placeholder="https://…"/>
              </label>}
              <label className="full">Appointment notes <span className="optional">Optional</span>
                <textarea placeholder={info.notes} value={notes} onChange={event => setNotes(event.target.value)}/>
              </label>
            </div>
            {currentItem && <p>{quote.duration} min · {formatMoney(quote.total, business.currency)}</p>}
            {currentItem && visit.length < 8 && <button className="visit-add" type="button" onClick={addToVisit}>Add to visit and choose another service</button>}
            {visit.length >= 8 && <p>A visit can contain up to eight services. Remove a service to add another.</p>}
          </section>}
        {(chosen || visit.length > 0) && <>
          <aside className="mobile-visit-summary" aria-label="Booking summary">
            <div><strong>{chosen?.name || `${visit.length} service${visit.length === 1 ? "" : "s"}`}</strong>
              <span>{formatMoney(visitTotal, business.currency)}{visitDeposit > 0 ? ` · Deposit ${formatMoney(visitDeposit, business.currency)}` : ""}</span>
            </div>
            <a href={chosen && !slot ? "#appointment-options" : "#review-visit"}>
              {chosen && !slot ? "Choose time" : "Review"}
            </a>
          </aside>
          <section className="public-form-card public-fields" id="review-visit">
            <label className="full">{business.payment_methods?.whatsapp_automatic ? "WhatsApp reminders" : "Contact phone"} <span className="optional">Optional</span>
              <input type="tel" placeholder="+254 712 345 678" value={phone} onChange={event => setPhone(event.target.value)}/>
            </label>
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
            <div><strong>{visit.length ? "Visit total" : chosen?.name} · {formatMoney(visitTotal, business.currency)}</strong>
              {visitDeposit > 0 && <p>Deposit option {formatMoney(visitDeposit, business.currency)}</p>}
              {Number(business.tax_percent) > 0 && <p>Amounts shown before tax.</p>}
              <p>{business.cancellation_policy}</p></div>
            {error && <p className="public-error" role="alert">{error}</p>}
            <button className="public-primary" disabled={submitting || !canSubmit || (visit.length >= 8 && Boolean(currentItem))}>{submitting ? "Sending request…" : visit.length ? "Request visit" : "Request appointment"}</button>
          </section>
        </>}
        {!chosen && !visit.length && error && <p className="public-error" role="alert">{error}</p>}
      </form>
    </>}
  </main>;
}
