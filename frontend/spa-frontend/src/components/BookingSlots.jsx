import { useEffect, useState } from "react";
import { getBookingSlots } from "../api/api";
import { useBusiness } from "../context/BusinessContext";

const empty = { today: "", practitioners: [], slots: [], location: null };

export default function BookingSlots({ service, staffLabel, optionKeys = "", visitDate = "", onChange }) {
  const { business } = useBusiness();
  const [date, setDate] = useState(visitDate);
  const [practitioner, setPractitioner] = useState("");
  const [picked, setPicked] = useState("");
  const [slots, setSlots] = useState(empty);
  const [pending, setPending] = useState(Boolean(service));
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);

  useEffect(() => {
    if (!service) return;
    const request = new AbortController();
    setPending(true);
    setError("");
    getBookingSlots({ service, date, therapist: practitioner, options: optionKeys }, request.signal)
      .then(({ data }) => setSlots(data))
      .catch(error => {
        if (!request.signal.aborted) setError(error.response?.data?.date?.[0] || "Availability could not be loaded.");
      })
      .finally(() => { if (!request.signal.aborted) setPending(false); });
    return () => request.abort();
  }, [service, date, practitioner, optionKeys, reload]);

  if (!service) return <p>Select a service to see available appointments.</p>;

  const latestDate = slots.today ? new Date(Date.parse(slots.today) + 180 * 86400000).toISOString().slice(0, 10) : undefined;
  const byTime = [...new Map([...slots.slots].reverse().map(slot => [slot.time, slot])).values()]
    .sort((a, b) => a.time.localeCompare(b.time));

  const reset = setter => event => {
    setter(event.target.value);
    setPicked("");
    onChange(null);
  };

  const pick = (time, therapist) => {
    setPicked(time);
    onChange(time && therapist ? { time, date, therapist } : null);
  };

  return <>
    {visitDate && <p className="slot-location">All services in this visit are booked for the same day.</p>}
    {slots.location && <p className="slot-location">Location: {slots.location}</p>}
    <div className="public-fields">
      <label>{staffLabel}
        <select value={practitioner} onChange={reset(setPractitioner)} disabled={!slots.practitioners.length}>
          <option value="">First available</option>
          {slots.practitioners.map(person => <option key={person.id} value={person.id}>{person.name}</option>)}
        </select>
      </label>
      <label>Date
        <input type="date" value={date} readOnly={Boolean(visitDate)} min={slots.today || undefined} max={latestDate} onChange={reset(setDate)} required/>
      </label>
    </div>
    {pending && <p role="status">Checking availability…</p>}
    {error && <p role="alert">{error} <button type="button" onClick={() => setReload(value => value + 1)}>Retry</button></p>}
    {date && !pending && !error && (byTime.length ? <fieldset className="slot-picker">
      <legend>Available times</legend>
      {byTime.map(slot => <label key={slot.time} className={picked === slot.time ? "selected" : ""}>
        <input type="radio" name="appointment-time" value={slot.time} checked={picked === slot.time}
          onChange={() => pick(slot.time, slot.therapist)} required/>
        {slot.time}
      </label>)}
    </fieldset> : <p>No times available on this date. Try another day or choose First available.</p>)}
    {!pending && !error && (!slots.practitioners.length || (date && !byTime.length)) && (
      <p role="status">{!slots.practitioners.length && "Online booking has no assigned team member for this service yet. "}
        {business.whatsapp_number ? <a href={`https://wa.me/${business.whatsapp_number.replace(/[^0-9]/g, "").replace(/^0/, "254")}`}>Contact reception on WhatsApp</a>
          : business.phone ? <a href={`tel:${business.phone.replace(/[^+0-9]/g, "")}`}>Call reception</a>
            : business.email ? <a href={`mailto:${business.email}`}>Email reception</a>
              : "Please contact reception directly for availability."}
      </p>
    )}
  </>;
}
