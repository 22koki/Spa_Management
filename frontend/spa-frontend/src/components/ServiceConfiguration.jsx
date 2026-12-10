import { useState } from "react";
import { createServiceOption, deleteServiceOption, updateServiceOption } from "../api/api";
import { formatMoney } from "../context/BusinessContext";

const newStage = { name: "", minutes: 15, processing: false };
const emptyOption = { name: "", duration: 0, price: "" };

export function ServiceStagesEditor({ stages, onChange }) {
  const edit = (index, change) => onChange(stages.map((stage, position) => position === index ? { ...stage, ...change } : stage));
  return <fieldset className="service-options wide">
    <legend>Salon service stages</legend>
    <p>Processing keeps the station reserved and frees the stylist between hands-on stages.</p>
    {stages.map((stage, index) => <div className="stage-editor-row" key={index}>
      <label>Stage name<input value={stage.name} onChange={event => edit(index, { name: event.target.value })} required maxLength={70}/></label>
      <label>Minutes<input type="number" value={stage.minutes} min="1" max="720"
        onChange={event => edit(index, { minutes: event.target.value === "" ? "" : Number(event.target.value) })} required/></label>
      <label>Processing<input type="checkbox" checked={Boolean(stage.processing)} disabled={index === 0}
        onChange={event => edit(index, { processing: event.target.checked })}/></label>
      <button type="button" onClick={() => onChange(stages.filter((_, item) => item !== index))}>Remove stage</button>
    </div>)}
    {stages.length < 12 && <button type="button" onClick={() => onChange([...stages, { ...newStage }])}>Add stage</button>}
  </fieldset>;
}

export function ServiceOptionsEditor({ service, currency, onSaved }) {
  const [values, setValues] = useState(emptyOption);
  const [option, setOption] = useState(null);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  const input = field => event => setValues({ ...values, [field]: event.target.value });

  async function run(operation, success) {
    setPending(true);
    setMessage("");
    try {
      await operation();
      await onSaved();
      setMessage(success);
      setOption(null);
      setValues(emptyOption);
    } catch (error) {
      const data = error.response?.data;
      setMessage(data ? Object.values(data).flat().join(" ") : "The option could not be saved.");
    } finally {
      setPending(false);
    }
  }

  function submit(event) {
    event.preventDefault();
    const data = { ...values, service: service.id };
    return run(() => option ? updateServiceOption(option, data) : createServiceOption(data), "Option saved.");
  }

  return <section className="panel service-editor">
    <h2>Bookable options for {service.name}</h2>
    <p>Each option adds its own price and time, for example nail art or gel removal.</p>
    {message && <p role="status">{message}</p>}
    <ul className="visit-items">{service.options?.map(item => <li key={item.id}>
      <span>{item.name} · {formatMoney(item.price, currency)} · +{item.duration} min</span>
      <button type="button" disabled={pending} onClick={() => { setOption(item.id); setValues(item); }}>Edit option</button>
      <button type="button" disabled={pending} onClick={() => run(() => deleteServiceOption(item.id), "Option removed.")}>Remove option</button>
    </li>)}</ul>
    <form className="service-editor-grid" onSubmit={submit}>
      <label>Option name<input value={values.name} onChange={input("name")} required maxLength={100}/></label>
      <label>Extra minutes<input type="number" min="0" max="720" value={values.duration} onChange={input("duration")} required/></label>
      <label>Extra price<input type="number" min="0" step="0.01" value={values.price} onChange={input("price")} required/></label>
      <div className="editor-actions"><button type="submit" disabled={pending}>{option ? "Save option" : "Add option"}</button>
        {option && <button type="button" onClick={() => { setOption(null); setValues(emptyOption); }}>Cancel edit</button>}</div>
    </form>
  </section>;
}
