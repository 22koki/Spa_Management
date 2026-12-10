import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { actOnWalkIn, addWalkIn, getBookingSlots, getServices, getUsers, getWalkIns, updateBookingStatus } from "../api/api";
import "./Workspace.css";

const blank = { service: "", client: "", guest_name: "", guest_phone: "", preferred_barber: "", notes: "" };

export default function WalkIns() {
  const [entries, setEntries] = useState([]);
  const [services, setServices] = useState([]);
  const [clients, setClients] = useState([]);
  const [barbers, setBarbers] = useState([]);
  const [form, setForm] = useState(blank);
  const [message, setMessage] = useState("");
  const [working, setWorking] = useState(null);
  const load = () => getWalkIns().then(({ data }) => setEntries(data));
  const report = error => {
    const data = error.response?.data;
    setMessage(data && typeof data === "object" ? Object.values(data).flat().join(" ") : "The queue could not be updated.");
  };

  useEffect(() => {
    getWalkIns().then(({ data }) => setEntries(data)).catch(() => setMessage("The queue could not be loaded."));
    getUsers().then(({ data }) => setClients(data.filter(person => person.role === "client"))).catch(() => setMessage("The client list could not be loaded."));
    getServices("barber").then(({ data }) => setServices(data)).catch(() => setMessage("Barber services could not be loaded."));
    const timer = window.setInterval(() => { getWalkIns().then(({ data }) => setEntries(data)).catch(() => {}); }, 30000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setBarbers([]);
    if (form.service) getBookingSlots({ service: form.service }, controller.signal)
      .then(({ data }) => setBarbers(data.practitioners)).catch(() => {});
    return () => controller.abort();
  }, [form.service]);

  const input = field => event => setForm({ ...form, [field]: event.target.value });

  async function submit(event) {
    event.preventDefault();
    setWorking("create");
    setMessage("");
    const { client, guest_name, guest_phone, preferred_barber, ...fields } = form;
    try {
      await addWalkIn({
        ...fields, preferred_barber: preferred_barber || null,
        ...(client ? { client } : { guest_name, guest_phone }),
      });
      setForm(blank);
      await load();
      setMessage("Guest added to the queue.");
    } catch (error) {
      report(error);
    } finally {
      setWorking(null);
    }
  }

  async function act(entry, action) {
    setWorking(entry.id);
    setMessage("");
    try {
      if (action === "complete") await updateBookingStatus(entry.booking, "completed");
      else await actOnWalkIn(entry.id, action);
      await load();
    } catch (error) {
      report(error);
    } finally {
      setWorking(null);
    }
  }

  const waiting = entries.filter(entry => entry.status === "waiting");
  const seated = entries.filter(entry => entry.status === "seated");

  return <div className="page workspace-page">
    <div className="page-header"><div><span className="eyebrow">Barber Shop</span><h1>Walk-in queue</h1></div>
      <button type="button" className="gold-button" onClick={() => load().catch(report)}>Refresh queue</button></div>
    {message && <p className="message" role="status">{message}</p>}
    <div className="workspace-grid">
      <section className="panel"><h2>Add a walk-in</h2><form className="compact-form" onSubmit={submit}>
        <label>Client<select value={form.client} onChange={input("client")}>
          <option value="">New walk-in guest</option>
          {clients.map(person => <option key={person.id} value={person.id}>{person.first_name ? `${person.first_name} ${person.last_name}` : person.username}</option>)}
        </select></label>
        {!form.client && <div className="two-fields">
          <label>Guest name<input value={form.guest_name} onChange={input("guest_name")} maxLength={150} required/></label>
          <label>Phone (optional)<input type="tel" value={form.guest_phone} onChange={input("guest_phone")} maxLength={30}/></label>
        </div>}
        <label>Barber service<select value={form.service} onChange={event => setForm({ ...form, service: event.target.value, preferred_barber: "" })} required>
          <option value="">Choose a service</option>{services.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
        <label>Preferred barber<select value={form.preferred_barber} onChange={input("preferred_barber")}>
          <option value="">Any available barber</option>{barbers.map(person => <option key={person.id} value={person.id}>{person.name}</option>)}
        </select></label>
        <label>Notes (optional)<textarea value={form.notes} onChange={input("notes")}/></label>
        <button className="submit-button" disabled={working === "create"}>Add to queue</button>
      </form></section>
      <section className="panel"><h2>Waiting ({waiting.length})</h2>
        {waiting.length ? <ol className="record-list">{waiting.map(entry => <li key={entry.id}>
          <article><div><b>{entry.client_name}</b><span>{entry.service_name} · {entry.preferred_barber_name || "Any available barber"}</span>
            <span>{entry.estimated_wait_minutes === 0 ? "Barber available now"
              : entry.estimated_wait_minutes != null ? `Estimated wait · about ${entry.estimated_wait_minutes} min`
                : "No reliable estimate yet"}</span>
            <span>Waiting {Math.max(0, Math.floor((Date.now() - Date.parse(entry.joined_at)) / 60000))} min</span></div>
            <div><button disabled={working === entry.id} onClick={() => act(entry, "seat")}>Seat now</button>
              <button disabled={working === entry.id} onClick={() => act(entry, "cancel")}>Remove</button></div></article>
        </li>)}</ol> : <p>No guests waiting.</p>}
        <h2>Seated today ({seated.length})</h2>
        <div className="record-list">{seated.map(entry => <article key={entry.id}>
          <div><b>{entry.client_name}</b><span>{entry.service_name} · {entry.booking_status}</span></div>
          <div>{entry.booking_status === "arrived" && <button disabled={working === entry.id} onClick={() => act(entry, "complete")}>Complete</button>}
            {entry.booking_status !== "cancelled" && <Link to={`/dashboard/payments?booking=${entry.booking}`}>Checkout</Link>}</div>
        </article>)}</div>
      </section>
    </div>
  </div>;
}
