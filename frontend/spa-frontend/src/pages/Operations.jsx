import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiErrorMessage, getDashboardReport, getBookings, getUsers, updateBookingStatus } from "../api/api";
import { formatMoney, useBusiness } from "../context/BusinessContext";
import { bookingLink, departmentEntries, departments } from "../departments";
import { Link } from "react-router-dom";
import "./Operations.css";

const statusActions = {
  pending: ["confirmed"], booked: ["confirmed"], confirmed: ["arrived", "no_show"], arrived: ["completed"],
};

const attentionCopy = {
  unconfirmed: "Confirm now to reduce drop-off",
  no_show: "Review and follow up with the guest",
  rebooking: "Send a thoughtful WhatsApp reminder",
};

export default function Operations() {
  const { business } = useBusiness();
  const [report, setReport] = useState(null);
  const [bookings, setBookings] = useState([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [focus, setFocus] = useState(null);
  const [filters, setFilters] = useState({ start: "", end: "", department: "", staff: "" });
  const [applied, setApplied] = useState({});
  const [staffOptions, setStaffOptions] = useState([]);
  const appointmentsRef = useRef(null);

  const load = useCallback(async (params = {}) => {
    setLoading(true);
    try {
      const [reportResponse, bookingResponse] = await Promise.all([
        getDashboardReport(params),
        getBookings(),
      ]);
      setReport(reportResponse.data);
      setBookings(bookingResponse.data);
      setError("");
      setLastUpdated(new Date());
    } catch (requestError) {
      setError(requestError.response?.data?.detail || "Could not load operations data. Your role may not have owner access.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    getUsers().then(({ data }) => setStaffOptions(data.filter(user => ["practitioner", "therapist"].includes(user.role))))
      .catch(() => {});
  }, [load]);

  const apply = event => {
    event.preventDefault();
    const params = Object.fromEntries(Object.entries(filters).filter(([, value]) => value));
    setApplied(params);
    load(params);
  };

  const exportReport = async () => {
    try {
      const { data } = await getDashboardReport({ ...applied, download: true });
      const file = URL.createObjectURL(new Blob([data], { type: "text/csv" }));
      const link = document.createElement("a");
      link.href = file;
      link.download = "spa-report.csv";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(file), 1000);
    } catch (error) {
      setError(apiErrorMessage(error, "The report could not be exported."));
    }
  };

  const move = async (id, status) => {
    try {
      await updateBookingStatus(id, status);
      await load(applied);
    } catch (requestError) {
      setError(apiErrorMessage(requestError, "The appointment could not be updated."));
    }
  };

  const focusedBookings = useMemo(() => {
    if (!focus) return bookings.filter(item => item.date === report?.date);
    const inPeriod = bookings.filter(item => (!report || (item.date >= report.start && item.date <= report.end))
      && (!applied.department || item.department === applied.department)
      && (!applied.staff || String(item.therapist) === String(applied.staff)));
    if (focus === "unconfirmed") return inPeriod.filter(item => ["pending", "booked"].includes(item.status));
    if (focus === "no_show") return inPeriod.filter(item => item.status === "no_show");
    if (focus === "rebooking") {
      const cutoff = new Date();
      cutoff.setHours(0, 0, 0, 0);
      cutoff.setDate(cutoff.getDate() - 28);
      return bookings.filter(item => item.status === "completed" && new Date(`${item.date}T00:00:00`) <= cutoff);
    }
    return bookings;
  }, [bookings, focus, report, applied]);

  const openAttention = kind => {
    setFocus(kind);
    window.setTimeout(() => appointmentsRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 0);
  };

  const sendWhatsAppReminder = booking => {
    const phone = normalizePhone(booking.client_phone);
    if (!phone) {
      setError(`${booking.client_name} does not have a WhatsApp number saved.`);
      return;
    }
    const message = `Hello ${booking.client_name}, this is a friendly reminder from ${business.name} about your ${booking.service_name} appointment on ${booking.date} at ${booking.time.slice(0, 5)}. Please reply here if you need any help or want to reschedule.`;
    window.open(`https://wa.me/${phone}?text=${encodeURIComponent(message)}`, "_blank", "noopener,noreferrer");
  };

  const fallbacks = [
    { kind: "unconfirmed", count: "—", label: "appointments need confirmation" },
    { kind: "no_show", count: "—", label: "no-shows today" },
    { kind: "rebooking", count: "—", label: "clients due for rebooking" },
  ];

  return <div className="ops-page">
    <header className="ops-head"><div><span>TODAY · BUSINESS OPERATIONS</span><h1>What needs attention</h1><p>Act on the work that protects revenue and guest trust.</p></div><div className="refresh-wrap"><button disabled={loading} onClick={() => load(applied)}>{loading ? "Refreshing…" : "Refresh"}</button>{lastUpdated && <small>Updated {lastUpdated.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</small>}</div></header>
    {error && <div className="ops-error">{error}<button onClick={() => setError("")} aria-label="Dismiss">×</button></div>}
    <form className="ops-panel calendar-filters" onSubmit={apply}>
      <label>From<input type="date" value={filters.start} onChange={event => setFilters({ ...filters, start: event.target.value })}/></label>
      <label>To<input type="date" min={filters.start || undefined} value={filters.end} onChange={event => setFilters({ ...filters, end: event.target.value })}/></label>
      <label>Department<select value={filters.department} onChange={event => setFilters({ ...filters, department: event.target.value })}>
        <option value="">All departments</option>{departmentEntries.map(([id, info]) => <option key={id} value={id}>{info.label}</option>)}
      </select></label>
      <label>Staff<select value={filters.staff} onChange={event => setFilters({ ...filters, staff: event.target.value })}>
        <option value="">All staff</option>{staffOptions.map(person => <option key={person.id} value={person.id}>{person.first_name || person.username} {person.last_name}</option>)}
      </select></label>
      <div className="calendar-step"><button disabled={loading} type="submit">Apply filters</button>
        <button disabled={!report || loading} onClick={exportReport} type="button">Export CSV</button></div>
    </form>
    <section className="metric-row"><Metric label="Net sales" value={formatMoney(report?.sales, business.currency)}/><Metric label="Appointments" value={report?.appointments ?? "—"}/><Metric label="Utilization" value={report ? `${report.staff_utilization}%` : "—"}/><Metric label="No-shows" value={report?.no_shows ?? "—"}/></section>
    {report?.departments && <section className="ops-panel department-overview">
      <h2>Departments</h2><p>{report.start} – {report.end} · {report.booked_minutes} of {report.scheduled_minutes} staff minutes booked</p>
      <div className="metric-row">{report.departments.map(department => <article className="metric" key={department.id}>
        <Link to={bookingLink(department.id)}>{department.label}</Link>
        <strong>{formatMoney(department.sales, business.currency)}</strong>
        <span>{department.appointments} {department.appointments === 1 ? "appointment" : "appointments"}</span>
      </article>)}</div>
    </section>}
    <section className="attention-grid">{(report?.attention || fallbacks).map((item, index) => <button type="button" className={`attention-card tone-${index} ${focus === item.kind ? "active" : ""}`} onClick={() => openAttention(item.kind)} key={item.kind}><b>{item.count}</b><div><h3>{item.label}</h3><p>{attentionCopy[item.kind] || "Open the relevant appointments"}</p></div><span aria-hidden="true">→</span></button>)}</section>
    <section className="ops-panel" ref={appointmentsRef}><div className="panel-title"><div><span>LIVE WORKFLOW</span><h2>{focus ? attentionTitle(focus) : "Appointments"}</h2></div><div>{focus && <button className="clear-focus" onClick={() => setFocus(null)}>Show all</button>}<small>booked → confirmed → arrived → completed</small></div></div><div className="appointment-list">{focusedBookings.length ? focusedBookings.slice(0, 12).map(booking => <article key={booking.id}><div><b>{booking.time?.slice(0, 5)}</b><small>{booking.date}</small></div><div className="appointment-main"><strong>{booking.client_name}</strong><span>{departments[booking.department]?.label} · {booking.service_name} · {booking.therapist_name}</span></div><em className={`booking-status ${booking.status}`}>{booking.status.replaceAll("_", " ")}</em><div className="status-actions"><button className="whatsapp-action" disabled={!booking.client_phone} title={booking.client_phone ? "Open a pre-filled WhatsApp reminder" : "No WhatsApp number saved"} onClick={() => sendWhatsAppReminder(booking)}>WhatsApp</button>{(statusActions[booking.status] || []).map(status => <button type="button" onClick={() => move(booking.id, status)} key={status}>{status.replaceAll("_", " ")}</button>)}</div></article>) : <p className="empty">No appointments need this action right now.</p>}</div></section>
    <section className="mvp-grid"><Info title="Staff & resources" lines={["Availability, breaks and time off", "Skills and certification matching", "Room and equipment conflict protection"]}/><Info title="Client safety" lines={["Preferences and visit history", "Allergies and contraindications", "Consent forms and private notes"]}/><Info title="Revenue controls" lines={["Deposits or full payment", "Discounts, taxes, tips and receipts", "Audit trail and daily reporting"]}/></section>
  </div>;
}

function normalizePhone(value = "") {
  const digits = value.replace(/\D/g, "");
  if (digits.startsWith("0") && digits.length === 10) return `254${digits.slice(1)}`;
  if ((digits.startsWith("7") || digits.startsWith("1")) && digits.length === 9) return `254${digits}`;
  return digits;
}

function attentionTitle(kind) {
  return {
    unconfirmed: "Appointments awaiting confirmation",
    no_show: "No-show follow-up",
    rebooking: "Clients due for rebooking",
  }[kind] || "Appointments";
}

function Metric({ label, value }) { return <article className="metric"><span>{label}</span><strong>{value}</strong></article>; }
function Info({ title, lines }) { return <article className="info-card"><h3>{title}</h3>{lines.map(line => <p key={line}>✓ {line}</p>)}</article>; }
