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

export default function BookingServicePhoto({ service, department }) {
  const treatment = department === "spa" ? treatmentPhotos.find(([pattern]) => pattern.test(service.name)) : undefined;
  if (department !== "spa" && !service.image_url) return null;

  const fallback = treatment
    ? <img src={treatment[1]} alt="" loading="lazy" width="720" height="468"/>
    : <span className="public-service-photo-fallback"/>;
  return <span className="public-service-photo" aria-hidden="true">
    <ServicePhoto url={service.image_url} fallback={fallback}/>
  </span>;
}
