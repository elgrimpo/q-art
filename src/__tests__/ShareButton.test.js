import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import ShareButton from "../_components/actions/ShareButton";
import { setImageSharing } from "../_utils/ImagesUtils";
import ImageFill from "../app/images/[imageId]/ImageFill";

jest.mock("../_utils/ImagesUtils", () => ({ setImageSharing: jest.fn() }));
jest.mock("@amplitude/analytics-browser", () => ({ track: jest.fn() }));
jest.mock("@/store", () => ({ useStore: () => ({ openAlert: jest.fn() }) }));
jest.mock("react-share", () => new Proxy({}, { get: () => () => null }));

const image = { _id: "id", watermarked_image_url: "/api/images/preview/id" };

test("owners must opt in before public sharing, and can withdraw", async () => {
  setImageSharing.mockImplementation(async (_, value) => ({ is_shared: value }));
  const changed = jest.fn();
  render(<ShareButton image={image} canManage onSharingChange={changed} />);
  fireEvent.click(screen.getByRole("button", { name: "Manage sharing" }));
  expect(screen.getByText(/Anyone can view and scan/)).toBeInTheDocument();
  expect(setImageSharing).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Make public"));
  fireEvent.click(await screen.findByText("Stop sharing"));
  await waitFor(() => expect(changed).toHaveBeenLastCalledWith("id", false));
  expect(setImageSharing.mock.calls).toEqual([["id", true], ["id", false]]);
});

test("other viewers cannot publish private images or withdraw public ones", () => {
  const { rerender } = render(<ShareButton image={image} />);
  expect(screen.queryByRole("button")).toBeNull();
  rerender(<ShareButton image={{ ...image, is_shared: true }} />);
  fireEvent.click(screen.getByRole("button", { name: "Share QR code" }));
  expect(screen.getByText("Copy public link")).toBeInTheDocument();
  expect(screen.queryByText("Stop sharing")).toBeNull();
});

test("detail never renders a stored original URL", () => {
  const paid = { ...image, unlocked: true, image_url: "private-original" };
  const { container, rerender } = render(<ImageFill image={paid} />);
  expect(container.querySelector("img")).toHaveAttribute("src", image.watermarked_image_url);
  rerender(<ImageFill image={{ ...paid, user_id: "owner" }} />);
  expect(container.querySelector("img")).toHaveAttribute("src", "/api/images/download/id");
});
