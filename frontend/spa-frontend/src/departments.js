export const departments = {
  spa: {
    label: "Spa", staff: "Practitioner",
    title: "Take a moment to unwind.",
    description: "Massage, facials and body treatments. Choose the care you need and make time for it.",
    menu: "Explore spa treatments", notes: "Tell us about preferences or sensitivities.",
  },
  barber: {
    label: "Barber Shop", staff: "Barber",
    title: "A good cut changes the day.",
    description: "From a clean fade to a shaped beard, find your cut and book a chair.",
    menu: "Find your cut", notes: "Your usual cut, preferred clipper length or a style you have in mind.",
  },
  nails: {
    label: "Nail Parlour", staff: "Nail technician",
    title: "Wear a little art.",
    description: "A fresh set, a glossy gel finish or a reset for your natural nails. Pick the appointment that suits your look.",
    menu: "Choose your nail service", notes: "Tell us your preferred shape, length or design, and if you need a removal.",
  },
  salon: {
    label: "Hair Salon", staff: "Stylist",
    title: "Make it a good hair day.",
    description: "Book braids, a blowout, a treatment or a colour consultation. Find a stylist for the look you want.",
    menu: "Explore hair services", notes: "Share your hair length, the style you want or any recent colour treatments.",
  },
};

export const departmentEntries = Object.entries(departments);

export function bookingLink(department = "spa", service) {
  const path = department === "spa" ? "/book" : `/book/${department}`;
  return service ? `${path}?service=${encodeURIComponent(service)}` : path;
}
