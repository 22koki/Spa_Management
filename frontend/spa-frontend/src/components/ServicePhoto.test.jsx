import { fireEvent, render, screen } from "@testing-library/react";
import ServicePhoto, { servicePhotoSource } from "./ServicePhoto";

const page = "https://www.pexels.com/photo/shaving-and-equipment-at-the-barbershop-12464837/";
const direct = "https://images.pexels.com/photos/12464837/pexels-photo-12464837.jpeg?auto=compress&cs=tinysrgb&w=1200";

test("converts Pexels photo pages into direct images and preserves direct image URLs", () => {
  expect(servicePhotoSource(page)).toBe(direct);
  expect(servicePhotoSource("https://www.pexels.com/fr-fr/photo/shaving-12464837/?share=1")).toBe(direct);
  expect(servicePhotoSource(direct)).toBe(direct);
  expect(servicePhotoSource("https://example.com/photo/image-12464837/")).toBe("https://example.com/photo/image-12464837/");
});

test("displays the fallback if loading fails and retries when the photo URL changes", () => {
  const fallback = <span>Department photo</span>;
  const { container, rerender } = render(<ServicePhoto url={page} fallback={fallback}/>);
  const image = container.querySelector("img");
  expect(image).toHaveAttribute("src", direct);
  fireEvent.load(image);
  expect(image).not.toHaveStyle({ opacity: "0" });

  fireEvent.error(image);
  expect(screen.getByText("Department photo")).toBeInTheDocument();
  expect(container.querySelector("img")).toBeNull();

  rerender(<ServicePhoto url="https://example.com/fresh.jpg" fallback={fallback}/>);
  expect(container.querySelector("img")).toHaveAttribute("src", "https://example.com/fresh.jpg");
});
