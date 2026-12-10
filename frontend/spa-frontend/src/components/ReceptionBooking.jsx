import { useEffect, useState } from "react";
import { apiErrorMessage, createBooking, createVisit, getServices, getUsers } from "../api/api";
import { departmentEntries, departments } from "../departments";
import { useBusiness } from "../context/BusinessContext";
import BookingSlots from "./BookingSlots";
import { ServiceOptions } from "./ServiceOptions";

export default function ReceptionBooking({ onBooked }) {
  const { business } = useBusiness();
  const [data, setData] = useState({ services: [], clients: [] });
  const [department, setDepartment] = useState("barber");
  const [service, setService] = useState("");
  const [client, setClient] = useState("");
  const [slot, setSlot] = useState(null);
  const [selection, setSelection] = useState([]);
  const [items, setItems] = useState([]);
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

  const chosen = data.services.find(item => String(item.id) === service);
  const current = slot && chosen ? { ...slot, service, option_ids: selection, notes } : null;
  const ready = Boolean(client && ((current && items.length < 8) || (!chosen && items.length)));

  function addItem() {
    if (!current || items.length >= 8) return;
    setItems([...items, { name: chosen.name, payload: current }]);
    setService("");
    setSlot(null);
    setSelection([]);
    setNotes("");
  }

  async function save(event) {
    event.preventDefault();
    if (!ready) return;
    setSaving(true);
    setMessage("");
    try {
      const payload = [...items.map(item => item.payload), ...(current ? [current] : [])];
      const { data } = payload.length > 1
        ? await createVisit({ items: payload, desk_client: client })
        : await createBooking({ ...payload[0], desk_client: client });
      const saved = Array.isArray(data) ? data : [data];
      setMessage(`${saved.map(item => item.service_name).join(" + ")} booked for ${saved[0].client_name}.`);
      setSlot(null);
      setItems([]);
      setSelection([]);
      setNotes("");
      setRequestKey(value => value + 1);
      onBooked();
    } catch (error) {
      setMessage(apiErrorMessage(error, "The appointment could not be booked."));
    } finally {
      setSaving(false);
    }
  }

  return <form className="panel reception-form" onSubmit={save}>
    <h2>Book for a client</h2>
    <div className="public-fields">
      <label>Department<select value={department} onChange={event => { setDepartment(event.target.value); setService(""); setSlot(null); setSelection([]); }}>
        {departmentEntries.map(([id, item]) => <option key={id} value={id}>{item.label}</option>)}
      </select></label>
      <label>Service<select value={service} onChange={event => { setService(event.target.value); setSlot(null); setSelection([]); }}>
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
    {items.length > 0 && <ul className="visit-items">{items.map((item, index) => <li key={index}>
      <span>{item.name} · {item.payload.date} · {item.payload.time}</span>
      <button type="button" onClick={() => { if (items.length === 1) setSlot(null); setItems(items.filter((_, position) => position !== index)); }}>Remove</button>
    </li>)}</ul>}
    {chosen && <>
      <ServiceOptions service={chosen} selection={selection} currency={business.currency} onChange={value => {
        setSelection(value);
        setSlot(null);
      }}/>
      <BookingSlots key={`${service}-${requestKey}-${selection.join(",")}-${items[0]?.payload.date || ""}`}
        service={service} staffLabel={departments[department].staff} optionKeys={selection.join(",")}
        visitDate={items[0]?.payload.date} manualTime={department === "spa"} onChange={setSlot}/>
      <div className="public-fields booking-notes"><label className="full">Appointment notes
        <textarea value={notes} onChange={event => setNotes(event.target.value)}/>
      </label></div>
      {current && items.length < 8 && <button type="button" className="visit-add" onClick={addItem}>Add another service</button>}
    </>}
    {message && <p role="status">{message}</p>}
    <button className="submit-button" disabled={saving || !ready}>{saving ? "Booking…" : items.length ? "Confirm visit" : "Confirm appointment"}</button>
  </form>;
}
