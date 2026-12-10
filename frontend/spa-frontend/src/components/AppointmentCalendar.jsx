import { useState } from "react";

function shiftDay(date, days) {
  const moved = new Date(`${date}T12:00:00Z`);
  moved.setUTCDate(moved.getUTCDate() + days);
  return moved.toISOString().slice(0, 10);
}

export default function AppointmentCalendar({ bookings, today, renderBooking }) {
  const [start, setStart] = useState(today);
  const [range, setRange] = useState(1);
  const [person, setPerson] = useState("");
  const [station, setStation] = useState("");
  const people = [...new Map(bookings.filter(row => row.therapist).map(row => [String(row.therapist), row.therapist_name]))];
  const rooms = [...new Map(bookings.filter(row => row.room).map(row => [String(row.room), row.room_name]))];
  const days = Array.from({ length: range }, (_, i) => shiftDay(start, i));
  const visible = bookings.filter(row => (!person || String(row.therapist) === person)
    && (!station || String(row.room) === station));

  return <section className="appointment-calendar" aria-label="Schedule calendar">
    <div className="panel calendar-filters">
      <label>Date<input type="date" value={start} onChange={event => event.target.value && setStart(event.target.value)}/></label>
      <label>View<select value={range} onChange={event => setRange(Number(event.target.value))}>
        <option value="1">Day</option><option value="7">Week</option>
      </select></label>
      <label>Staff<select value={person} onChange={event => setPerson(event.target.value)}>
        <option value="">All staff</option>
        {people.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
      </select></label>
      <label>Station<select value={station} onChange={event => setStation(event.target.value)}>
        <option value="">All stations</option>
        {rooms.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
      </select></label>
      <div className="calendar-step">
        <button type="button" onClick={() => setStart(shiftDay(start, -range))}>Previous</button>
        <button type="button" onClick={() => setStart(today)}>Today</button>
        <button type="button" onClick={() => setStart(shiftDay(start, range))}>Next</button>
      </div>
    </div>
    {days.map(date => {
      const rows = visible.filter(row => row.date === date);
      return <section key={date} className="calendar-day">
        <h2>{new Date(`${date}T12:00:00Z`).toLocaleDateString(undefined, {
          weekday: "long", month: "short", day: "numeric", timeZone: "UTC",
        })}</h2>
        {rows.length ? <div className="appointment-grid">{rows.map(renderBooking)}</div> :
          <p className="panel">No appointments match this date and these filters.</p>}
      </section>;
    })}
  </section>;
}
