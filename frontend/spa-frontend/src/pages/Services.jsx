import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiErrorMessage, createService, deleteService, getLocations, getServices, getSkills, updateService } from "../api/api";
import { formatMoney, useBusiness } from "../context/BusinessContext";
import { bookingLink, departmentEntries, departments } from "../departments";
import { ServiceOptionsEditor, ServiceStagesEditor } from "../components/ServiceConfiguration";
import ServicePhoto from "../components/ServicePhoto";
import BookingSlots from "../components/BookingSlots";
import "./Services.css";

const emptyForm = { name: "", description: "", duration: 60, price: "", cleanup_buffer: 15, deposit_percent: 30, preparation: "", aftercare: "", department: "spa", image_url: "", location: null, required_skills: [], stages: [] };

export default function Services({ user }) {
  const { business } = useBusiness();
  const [services, setServices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [department, setDepartment] = useState("");
  const [options, setOptions] = useState({ locations: [], skills: [] });
  const [error, setError] = useState("");
  const [form, setForm] = useState(emptyForm);
  const [editing, setEditing] = useState(null);
  const [preview, setPreview] = useState(null);
  const [showForm, setShowForm] = useState(false);
  const [saving, setSaving] = useState(false);
  const canManage = user?.is_staff || ["owner", "manager", "admin"].includes(user?.role);
  const isClient = user?.role === "client";

  const load = () => getServices().then(response => setServices(response.data)).catch(() => setError("We couldn't load the treatment menu right now.")).finally(() => setLoading(false));
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!canManage) return;
    Promise.all([getLocations(), getSkills()])
      .then(([locations, skills]) => setOptions({ locations: locations.data, skills: skills.data }))
      .catch(() => setError("Locations and skills could not be loaded."));
  }, [canManage]);
  const shown = services.filter(service => !department || department === service.department);

  const startEdit = service => {
    setEditing(service.id);
    setForm({ ...emptyForm, ...service, required_skills: service.required_skills || [] });
    setShowForm(true);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };
  const reset = () => { setEditing(null); setForm(emptyForm); setShowForm(false); setError(""); };
  const save = async event => {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      if (editing) await updateService(editing, form); else await createService(form);
      await load();
      setDepartment(form.department);
      reset();
    } catch (requestError) {
      setError(apiErrorMessage(requestError, "The service could not be saved."));
    } finally { setSaving(false); }
  };
  const updateStages = stages => {
    const normalized = stages.map((stage, index) => index === 0 ? { ...stage, processing: false } : stage);
    setForm(current => ({
      ...current, stages: normalized,
      duration: stages.length ? stages.reduce((sum, stage) => sum + Number(stage.minutes), 0) : current.duration,
    }));
  };

  const remove = async service => {
    if (!window.confirm(`Archive ${service.name}? Customers will no longer be able to book it.`)) return;
    try { await deleteService(service.id); await load(); } catch { setError("The service could not be archived."); }
  };

  return <div className="page">
    <div className="page-header"><div><span className="eyebrow">{canManage ? "SERVICE CATALOGUE" : "CURATED FOR YOU"}</span><h1>{canManage ? "Services and pricing" : "Explore services"}</h1></div>{canManage && <button className="gold-button service-add" onClick={() => { setShowForm(!showForm); setEditing(null); setForm({ ...emptyForm, department: department || "spa" }); }}>{showForm ? "Close" : "+ Add service"}</button>}</div>
    <p className="services-intro">{canManage ? "Manage the bookable menu, pricing and schedules for all four departments." : "Compare services across the spa, barber shop, nail parlour and hair salon."}</p>
    <label className="department-filter">Department
      <select value={department} onChange={event => setDepartment(event.target.value)}>
        <option value="">All departments</option>
        {departmentEntries.map(([id, info]) => <option key={id} value={id}>{info.label}</option>)}
      </select>
      {department && <Link to={bookingLink(department)}>View booking page</Link>}
    </label>
    {error && <p className="ops-error">{error}</p>}
    {canManage && showForm && <form className="panel service-editor" onSubmit={save}><h2>{editing ? "Edit service" : "Create a service"}</h2><div className="service-editor-grid">
      <label>Department<select value={form.department} onChange={event => setForm({ ...form, department: event.target.value, stages: event.target.value === "salon" ? form.stages : [] })}>
        {departmentEntries.map(([id, info]) => <option key={id} value={id}>{info.label}</option>)}
      </select></label>
      <label>Location<select value={form.location ?? ""} onChange={event => setForm({ ...form, location: event.target.value || null })}>
        <option value="">No fixed location</option>
        {options.locations.filter(location => location.is_active).map(location => <option key={location.id} value={location.id}>{location.name}</option>)}
      </select></label>
      <label className="wide">Service photo URL<input type="url" value={form.image_url} onChange={event => setForm({ ...form, image_url: event.target.value })}/><small>Paste a direct image URL or a Pexels photo page link.</small></label>
      {options.skills.length > 0 && <label className="wide">Required skills (optional)<select multiple value={form.required_skills.map(String)}
        onChange={event => setForm({ ...form, required_skills: Array.from(event.target.selectedOptions, option => Number(option.value)) })}>
        {options.skills.map(skill => <option key={skill.id} value={skill.id}>{skill.name}</option>)}
      </select></label>}
      <label>Service name<input value={form.name} onChange={event => setForm({ ...form, name: event.target.value })} required/></label><label>Price ({business.currency})<input type="number" min="0" step="0.01" value={form.price} onChange={event => setForm({ ...form, price: event.target.value })} required/></label><label>Duration (minutes)<input type="number" min="1" max="1439" readOnly={form.stages.length > 0} value={form.duration} onChange={event => setForm({ ...form, duration: event.target.value })} required/></label><label>Cleanup buffer<input type="number" min="0" value={form.cleanup_buffer} onChange={event => setForm({ ...form, cleanup_buffer: event.target.value })}/></label><label>Deposit (%)<input type="number" min="0" max="100" value={form.deposit_percent} onChange={event => setForm({ ...form, deposit_percent: event.target.value })}/></label><label className="wide">Description<textarea value={form.description} onChange={event => setForm({ ...form, description: event.target.value })} required/></label><label className="wide">Preparation instructions<textarea value={form.preparation} onChange={event => setForm({ ...form, preparation: event.target.value })}/></label><label className="wide">Aftercare instructions<textarea value={form.aftercare} onChange={event => setForm({ ...form, aftercare: event.target.value })}/></label>
      {form.department === "salon" && <ServiceStagesEditor stages={form.stages} onChange={updateStages}/>}
      </div><div className="editor-actions"><button type="button" onClick={reset}>Cancel</button><button className="submit-button" disabled={saving}>{saving ? "Saving…" : editing ? "Save changes" : "Create service"}</button></div></form>}
    {canManage && showForm && editing && services.some(service => service.id === editing) &&
      <ServiceOptionsEditor key={editing} service={services.find(service => service.id === editing)} currency={business.currency} onSaved={load}/>}
    {preview && <section className="panel service-editor" id="availability-preview">
      <h2>Availability preview for {preview.name}</h2>
      <p>Choose a day to see the same slots customers can book. Add staff assignments and shifts under Team &amp; Resources.</p>
      <BookingSlots key={preview.id} service={preview.id} staffLabel={departments[preview.department]?.staff || "Team member"} onChange={() => {}}/>
      <button type="button" onClick={() => setPreview(null)}>Close preview</button>
    </section>}
    <div className="treatment-grid">{shown.map((service, index) => <article className="treatment-card" key={service.id}><div className={`treatment-photo ${service.department === "spa" ? `photo-${index % 3}` : `catalogue-photo-${service.department}`}`} aria-hidden="true">
      <ServicePhoto url={service.image_url} className="service-photo"/>
    </div><div className="treatment-body"><span className="eyebrow">{departments[service.department]?.label}</span><h2>{service.name}</h2><p>{service.description}</p><div className="treatment-meta"><span>◷ {service.duration} min</span><span>•</span><span>{formatMoney(service.price, business.currency)}</span></div>{isClient && <Link className="treatment-link" to={bookingLink(service.department, service.id)}><span>Book this service</span><span>→</span></Link>}{canManage && <div className="service-actions"><button onClick={() => startEdit(service)}>Edit</button><a href="#availability-preview" onClick={() => setPreview(service)}>Preview times</a><button onClick={() => remove(service)}>Archive</button></div>}</div></article>)}</div>
    {loading && <p role="status">Loading services…</p>}
    {!loading && shown.length === 0 && !error && <div className="panel empty">No bookable services in this department yet.</div>}
  </div>;
}
