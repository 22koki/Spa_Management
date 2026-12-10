import { formatMoney } from "../context/BusinessContext";

export function ServiceOptions({ service, selection, onChange, currency }) {
  if (!service.options?.length) return null;
  return <fieldset className="service-options">
    <legend>Customize your service</legend>
    {service.options.map(option => <label key={option.id}>
      <input type="checkbox" checked={selection.includes(option.id)}
        onChange={event => onChange(event.target.checked ? [...selection, option.id] : selection.filter(id => id !== option.id))}/>
      <span>{option.name}</span>
      <small>{formatMoney(option.price, currency)}{option.duration ? ` · +${option.duration} min` : ""}</small>
    </label>)}
  </fieldset>;
}

export function itemQuote(service, selection) {
  const options = service.options?.filter(option => selection.includes(option.id)) || [];
  const total = options.reduce((current, option) => current + Number(option.price), Number(service.price));
  return {
    total,
    deposit: total * Number(service.deposit_percent) / 100,
    duration: options.reduce((current, option) => current + option.duration, service.duration),
  };
}
