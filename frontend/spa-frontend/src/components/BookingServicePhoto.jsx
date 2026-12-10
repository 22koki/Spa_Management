import ServicePhoto from "./ServicePhoto";
import aromatherapy from "../assets/treatments/aromatherapy.webp";
import deepTissue from "../assets/treatments/deep-tissue.webp";
import facial from "../assets/treatments/facial.webp";
import hotStone from "../assets/treatments/hot-stone.webp";
import swedish from "../assets/treatments/swedish.webp";

const treatmentPhotos = [
  [/aromatherapy/i, aromatherapy],
  [/deep\s+tissue/i, deepTissue],
  [/facial/i, facial],
  [/hot[\s-]+stone/i, hotStone],
  [/swedish/i, swedish],
];

const stockByDepartment = {
  barber: [[/beard/i, "19287848"]],
  nails: [[/manicure|removal|polish/i, "6135686"]],
  salon: [[/colou?r/i, "4981476"], [/silk press|blowout/i, "5368629"]],
};

export default function BookingServicePhoto({ service, department }) {
  const treatment = department === "spa" ? treatmentPhotos.find(([pattern]) => pattern.test(service.name)) : undefined;

  const stock = stockByDepartment[department]?.find(([pattern]) => pattern.test(service.name))?.[1];
  const fallback = treatment
    ? <img src={treatment[1]} alt="" loading="lazy" width="720" height="468"/>
    : <span className="public-service-photo-fallback"/>;
  return <span className="public-service-photo" aria-hidden="true">
    <ServicePhoto url={service.image_url} fallback={stock
      ? <ServicePhoto url={`https://images.pexels.com/photos/${stock}/pexels-photo-${stock}.jpeg?auto=compress&cs=tinysrgb&w=800`} fallback={fallback}/>
      : fallback}/>
  </span>;
}
