import { bookingLink, departmentEntries } from "./departments";

test("all departments have dedicated links and old spa service links still work", () => {
  expect(departmentEntries.map(([department]) => bookingLink(department))).toEqual([
    "/book", "/book/barber", "/book/nails", "/book/salon",
  ]);
  expect(bookingLink("spa", 42)).toBe("/book?service=42");
  expect(bookingLink("nails", 42)).toBe("/book/nails?service=42");
});
