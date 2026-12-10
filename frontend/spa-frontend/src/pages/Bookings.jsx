import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { apiErrorMessage, getBookings, rescheduleBooking, updateBookingStatus } from "../api/api";
import { formatMoney, useBusiness } from "../context/BusinessContext";
import "./Bookings.css";
import { bookingLink, departmentEntries, departments } from "../departments";
import ReceptionBooking from "../components/ReceptionBooking";
import AppointmentCalendar from "../components/AppointmentCalendar";
import SalonQuote from "../components/SalonQuote";

const prettyDate = value => new Date(`${value}T00:00:00`).toLocaleDateString(undefined, {
  weekday: "short",
  month: "short",
  day: "numeric",
});

const movable = ["pending", "booked", "confirmed"];

export default function Bookings({ user }) {
  const { business } = useBusiness();
  const [bookings, setBookings] = useState([]);
  const [tab, setTab] = useState("upcoming");
  const [department, setDepartment] = useState("");
  const [showReception, setShowReception] = useState(false);
  const [error, setError] = useState("");
  const [working, setWorking] = useState(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [moving, setMoving] = useState(null);
  const [newDate, setNewDate] = useState("");
  const [newTime, setNewTime] = useState("");
  const isClient = user?.role === "client";
  const canBookAtReception = user?.is_staff || ["owner", "manager", "admin", "receptionist"].includes(user?.role);
  const isPractitioner = ["therapist", "practitioner"].includes(user?.role);

  const today = new Intl.DateTimeFormat("sv-SE", {
    timeZone: business.timezone || "Africa/Nairobi", dateStyle: "short",
  }).format(new Date());

  const load = async () => {
    try {
      const response = await getBookings();
      setBookings(response.data);
      setError("");
    } catch {
      setError("We couldn't load the appointments.");
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { load(); }, []);

  const { upcoming, past, sorted } = useMemo(() => {
    const query = search.trim().toLowerCase();
    const sorted = bookings.filter(item => (!department || item.department === department) &&
      [item.client_name, item.therapist_name, item.service_name, item.id].join(" ").toLowerCase().includes(query)).sort((a, b) => new Date(`${a.date}T${a.time}`) - new Date(`${b.date}T${b.time}`));
    return {
      sorted,
      upcoming: sorted.filter(item => item.date >= today && !["completed", "cancelled", "no_show"].includes(item.status)),
      past: sorted.filter(item => item.date < today || ["completed", "cancelled", "no_show"].includes(item.status)).reverse(),
    };
  }, [bookings, department, search, today]);

  const move = async (booking, status) => {
    if (status === "cancelled" && !window.confirm("Cancel this booking? If it contains multiple services, the whole visit will be cancelled.")) return;
    setWorking(booking.id);
    try {
      await updateBookingStatus(booking.id, status, "", status === "cancelled" && Boolean(booking.visit));
      await load();
    } catch (requestError) {
      const data = requestError.response?.data;
      setError(data ? Object.values(data).flat().join(" ") : "The appointment could not be updated.");
    } finally {
      setWorking(null);
    }
  };

  const openMove = booking => {
    setMoving(booking);
    setNewDate(booking.date);
    setNewTime(booking.time.slice(0, 5));
    setError("");
  };

  const saveMove = async event => {
    event.preventDefault();
    setWorking(moving.id);
    try {
      await rescheduleBooking(moving.id, newDate, newTime);
      setMoving(null);
      await load();
    } catch (requestError) {
      setError(apiErrorMessage(requestError, "The appointment could not be moved."));
    } finally {
      setWorking(null);
    }
  };

  const shown = tab === "upcoming" ? upcoming : past;
  const next = upcoming[0];
  const title = isClient ? "My Bookings" : isPractitioner ? "My Schedule" : "Appointments";
  const eyebrow = isClient ? "YOUR WELLNESS CALENDAR" : isPractitioner ? "SERVICE DELIVERY" : "TEAM CALENDAR";

  const renderBooking = booking => <article className="appointment-card" key={booking.id}><div className="appointment-top"><div><span className="eyebrow">{prettyDate(booking.date)} · {departments[booking.department]?.label}</span><h3>{booking.service_name}</h3></div><span className={`status ${booking.status}`}>{booking.status.replaceAll("_", " ")}</span></div><div className="appointment-details">◷ {booking.time.slice(0, 5)} · {booking.duration} minutes<br/>{isClient ? `${departments[booking.department]?.staff || "Practitioner"}: ${booking.therapist_name}` : `◎ Guest: ${booking.client_name}`}<br/>{formatMoney(booking.price, business.currency)} · {booking.is_paid ? "Paid" : "Payment pending"}{booking.visit && <><br/>Visit #{booking.visit}</>}{booking.options_snapshot?.length > 0 && <><br/>{booking.options_snapshot.map(option => option.name).join(", ")}</>}{booking.stages_snapshot?.length > 0 && <AppointmentStages booking={booking}/>}{booking.room_name && <><br/>{booking.room_name}</>}{booking.notes && <><br/>{booking.notes}</>}
      {booking.reference_photo_url && <><br/><a href={booking.reference_photo_url} target="_blank" rel="noreferrer">View nail reference</a></>}{booking.whatsapp_reminder_status && <><br/>◉ WhatsApp reminder {booking.whatsapp_reminder_status}</>}</div><div className="appointment-actions">{isClient && !booking.is_paid && tab === "upcoming" && <Link className="primary" to={`/dashboard/payments?booking=${booking.checkout?.booking || booking.id}`}>Pay now</Link>}{isClient && <Link to={bookingLink(booking.department, booking.service)}>Book again</Link>}{(isClient || canBookAtReception) && movable.includes(booking.status) && <>
        <button type="button" onClick={() => openMove(booking)}>Move</button>
        <button disabled={working === booking.id} onClick={() => move(booking, "cancelled")}>Cancel</button>
      </>}
      {canBookAtReception && booking.checkout?.billable && !booking.checkout.settled &&
        <Link to={`/dashboard/payments?booking=${booking.checkout.booking}`}>Checkout</Link>}{!isClient && tab !== "past" && <StatusActions booking={booking} working={working} move={move}/>}</div>
    {booking.department === "salon" && booking.status === "completed" && (isClient || canBookAtReception) &&
      <SalonQuote booking={booking} customer={isClient} currency={business.currency} onSaved={load}/>}
    </article>;

  return <div className="page">
    <div className="page-header booking-page-header"><div><span className="eyebrow">{eyebrow}</span><h1>{title}</h1></div>{isClient && <Link className="gold-button" to="/dashboard/book">Book a service</Link>}{canBookAtReception && <button className="gold-button" type="button" aria-expanded={showReception}
      onClick={() => setShowReception(value => !value)}>{showReception ? "Close booking form" : "Book for a client"}</button>}</div>
    {showReception && canBookAtReception && <ReceptionBooking onBooked={load}/>}
    <label className="department-filter">Department
      <select value={department} onChange={event => setDepartment(event.target.value)}>
        <option value="">All departments</option>
        {departmentEntries.map(([id, item]) => <option key={id} value={id}>{item.label}</option>)}
      </select>
    </label>
    {canBookAtReception && <label className="department-filter">Find appointment
      <input type="search" value={search} onChange={event => setSearch(event.target.value)} placeholder="Client, service or booking number"/>
    </label>}
    {moving && <form className="panel calendar-filters" onSubmit={saveMove}>
      <h2>Move {moving.visit ? "visit" : "appointment"}</h2>
      <p>{moving.visit ? "All services move together. " : ""}Payments stay on the booking.</p>
      <label>New date<input type="date" min={today} value={newDate} onChange={event => setNewDate(event.target.value)} required/></label>
      <label>New time<input type="time" value={newTime} onChange={event => setNewTime(event.target.value)} required/></label>
      <div className="calendar-step"><button type="submit" disabled={working === moving.id}>Save new time</button>
      <button type="button" onClick={() => setMoving(null)}>Close</button></div>
    </form>}
    {error && <p className="message" role="alert">{error}</p>}
    {next && <section className="next-appointment"><div className="date-tile"><small>{new Date(`${next.date}T00:00:00`).toLocaleString("default", { month: "short" })}</small><strong>{new Date(`${next.date}T00:00:00`).getDate()}</strong></div><div><small>NEXT APPOINTMENT</small><h2>{next.service_name}</h2><p>{next.time.slice(0, 5)} · {next.duration} min · {isPractitioner ? next.client_name : `with ${next.therapist_name}`}</p></div>{isClient && !next.is_paid && <Link className="gold-button" to={`/dashboard/payments?booking=${next.checkout?.booking || next.id}`}>Pay now →</Link>}</section>}
    <div className="booking-tabs">{canBookAtReception && <button className={tab === "calendar" ? "active" : ""} onClick={() => setTab("calendar")}>Calendar</button>}<button className={tab === "upcoming" ? "active" : ""} onClick={() => setTab("upcoming")}>Upcoming ({upcoming.length})</button><button className={tab === "past" ? "active" : ""} onClick={() => setTab("past")}>Past ({past.length})</button></div>
    {loading ? <div className="panel" role="status">Loading appointments…</div>
      : tab === "calendar" ? <AppointmentCalendar bookings={sorted} today={today} renderBooking={renderBooking}/>
      : <div className="appointment-grid">{shown.map(renderBooking)}</div>}
    {!loading && tab !== "calendar" && shown.length === 0 && !error && <div className="panel empty"><h2>{tab === "upcoming" ? "The calendar is clear" : "No past appointments yet"}</h2><p>{isClient ? "Choose a treatment and make time for yourself." : "Appointments assigned to this workspace will appear here."}</p>{isClient && tab === "upcoming" && <Link className="gold-button" to="/dashboard/book">Book your first treatment</Link>}</div>}
  </div>;
}

function StatusActions({ booking, working, move }) {
  const actions = {
    pending: [["confirmed", "Confirm"]],
    booked: [["confirmed", "Confirm"]],
    confirmed: [["arrived", "Mark arrived"], ["no_show", "No-show"]],
    arrived: [["completed", "Complete"]],
  }[booking.status] || [];
  return actions.map(([status, label]) => <button className={status === "completed" ? "primary-action" : ""} disabled={working === booking.id} key={status} onClick={() => move(booking, status)}>{label}</button>);
}

function AppointmentStages({ booking }) {
  const [hours, minutes] = booking.time.split(":").map(Number);
  let starts = hours * 60 + minutes;
  const clock = value => `${String(Math.floor(value / 60)).padStart(2, "0")}:${String(value % 60).padStart(2, "0")}`;
  return <details className="appointment-stages"><summary>View service stages</summary><ul>
    {booking.stages_snapshot.map((stage, index) => {
      const start = starts;
      starts += stage.minutes;
      return <li key={index}>{clock(start)}–{clock(starts)} · {stage.name}{stage.processing ? " (processing)" : ""}</li>;
    })}
  </ul></details>;
}
