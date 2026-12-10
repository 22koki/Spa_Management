import { useState } from "react";
import { apiErrorMessage, updateSalonQuote } from "../api/api";
import { formatMoney } from "../context/BusinessContext";

export default function SalonQuote({ booking, customer, currency, onSaved }) {
  const [editing, setEditing] = useState(false);
  const [description, setDescription] = useState(booking.salon_quote?.description || "");
  const [amount, setAmount] = useState(booking.salon_quote?.amount || "");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const quote = booking.salon_quote;

  const save = async data => {
    setSaving(true);
    setError("");
    try {
      await updateSalonQuote(booking.id, data);
      setEditing(false);
      await onSaved();
    } catch (problem) {
      setError(apiErrorMessage(problem, "The quote could not be saved."));
    } finally {
      setSaving(false);
    }
  };

  return <div className="salon-quote">
    {quote && <><strong>Salon quote · {formatMoney(quote.amount, currency)}</strong>
      <p>{quote.description} · {quote.status}</p></>}
    {customer && quote?.status === "offered" && <div className="calendar-step">
      <button type="button" disabled={saving} onClick={() => save({ decision: "accepted" })}>Accept quote</button>
      <button type="button" disabled={saving} onClick={() => save({ decision: "declined" })}>Decline quote</button>
    </div>}
    {!customer && quote?.status !== "accepted" && !editing &&
      <button type="button" onClick={() => setEditing(true)}>{quote ? "Revise quote" : "Offer salon quote"}</button>}
    {editing && <form className="calendar-filters" onSubmit={event => { event.preventDefault(); save({ description, amount }); }}>
      <label>Scope<input value={description} required maxLength={500} onChange={event => setDescription(event.target.value)}/></label>
      <label>Quote ({currency})<input type="number" value={amount} min="0.01" step="0.01" required onChange={event => setAmount(event.target.value)}/></label>
      <button type="submit" disabled={saving}>Send quote</button>
      <button type="button" onClick={() => setEditing(false)}>Close</button>
    </form>}
    {quote?.status === "accepted" && <p>Contact reception to schedule the quoted work.</p>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
