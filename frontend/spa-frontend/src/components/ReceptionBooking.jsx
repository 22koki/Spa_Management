import { useEffect, useState } from "react";
import { createBooking, getServices, getUsers } from "../api/api";
import { departmentEntries, departments } from "../departments";
import BookingSlots from "./BookingSlots";

export default function ReceptionBooking({ onBooked }) {
  const [data, setData] = useState({ services: [], clients: [] });
  const [department, setDepartment] = useState("barber");
  const [service, setService] = useState("");
  const [client, setClient] = useState("");
  const [slot, setSlot] = useState(null);
  const [notes, setNotes] = useState("");
  const [message, setMessage] = useState("");
  const [saving, setSaving] = useState(false);
  const [requestKey, setRequestKey] = useState(0);

  useEffect(() => {
    let current = true;
    Promise.all([getServices(), getUsers()]).then(([services, users]) => {
      if (current) setData({ services: services.data, clients: users.data.filter(person => person.role === "client") });
    }).catch(() => { if (current) setMessage("Could not load the services and client list."); });
    return () => { current = false; };
  }, []);

  async function save(event) {
    event.preventDefault();
    if (!slot) return;
    setSaving(true);
    setMessage("");
    try {
      const { data } = await createBooking({ ...slot, service, desk_client: client, notes });
      setMessage(`${data.service_name} booked for ${data.client_name} at ${data.time.slice(0, 5)}.`);
      setSlot(null);
      setNotes("");
      setRequestKey(value => value + 1);
      onBooked();
    } catch (error) {
      const data = error.response?.data;
      setMessage(data && typeof data === "object" ? Object.values(data).flat().join(" ") : "The appointment could not be booked.");
    } finally {
      setSaving(false);
    }
  }

  return <form className="panel reception-form" onSubmit={save}>
    <h2>Book for a client</h2>
    <div className="public-fields">
      <label>Department<select value={department} onChange={event => { setDepartment(event.target.value); setService(""); setSlot(null); }}>
        {departmentEntries.map(([id, item]) => <option key={id} value={id}>{item.label}</option>)}
      </select></label>
      <label>Service<select value={service} onChange={event => { setService(event.target.value); setSlot(null); }} required>
        <option value="">Choose a service</option>
        {data.services.filter(item => item.department === department).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      <label className="full">Client<select value={client} onChange={event => setClient(event.target.value)} required>
        <option value="">Select an existing client</option>
        {data.clients.map(person => <option key={person.id} value={person.id}>
          {[`${person.first_name} ${person.last_name}`.trim() || person.username, person.phone || person.username].join(" · ")}
        </option>)}
      </select></label>
    </div>
    <BookingSlots key={`${service}-${requestKey}`} service={service} staffLabel={departments[department].staff}
      manualTime={department === "spa"} onChange={setSlot}/>
    <div className="public-fields booking-notes"><label className="full">Appointment notes
      <textarea value={notes} onChange={event => setNotes(event.target.value)}/>
    </label></div>
    {message && <p role="status">{message}</p>}
    <button className="submit-button" disabled={saving || !slot || !client}>{saving ? "Booking…" : "Confirm appointment"}</button>
  </form>;
}
