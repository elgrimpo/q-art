import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import UseCasesCarousel from "../app/(main_pages)/generate/UseCasesCarousel";
import { generateCarouselCards, useCases } from "../_utils/useCases";
import { trackCreatorEvent } from "../_utils/creatorAnalytics";

jest.mock("../_utils/creatorAnalytics", () => ({ trackCreatorEvent: jest.fn() }));

test("renders 36 descriptive links to the six use-case pages", () => {
  render(<UseCasesCarousel />);
  const links = screen.getAllByRole("link");
  const cards = generateCarouselCards();
  expect(links).toHaveLength(36);
  expect(new Set(cards.map(({ assetId }) => assetId)).size).toBe(links.length);
  expect(new Set(links.map((link) => link.getAttribute("href")))).toEqual(
    new Set(useCases.map(({ slug }) => `/use-cases/${slug}`)),
  );
  links.forEach((link, index) => {
    expect(link).toHaveAccessibleName(`${cards[index].title} ${cards[index].description}`);
    expect(link).toHaveAttribute("href", cards[index].href);
  });
  expect(links[0]).toHaveAccessibleName(/Wedding invitations/);
  expect(screen.getByRole("button", { name: "Previous" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Next" })).toBeInTheDocument();
});

test("tracks only the public use-case slug and stable placement ID on activation", () => {
  render(<UseCasesCarousel />);
  fireEvent.click(screen.getByRole("link", { name: /Wedding invitations/ }));
  expect(trackCreatorEvent).toHaveBeenCalledWith("Use Case Carousel Opened", {
    use_case: "weddings",
    card_id: "watercolor-wedding-stationery",
  });
});
