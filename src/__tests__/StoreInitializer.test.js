import { render, screen, waitFor } from "@testing-library/react";
import { signIn } from "next-auth/react";
import { usePathname } from "next/navigation";
import { StoreInitializer } from "../_components/StoreInitializer";

jest.mock("next-auth/react", () => ({ signIn: jest.fn(), useSession: () => ({ data: null }) }));
jest.mock("next/navigation", () => ({ usePathname: jest.fn() }));

const signedOut = { needsAnonymousAuth: true, callbackUrl: "http://localhost" };

afterEach(() => {
  jest.clearAllMocks();
  window.history.replaceState(null, "", "/");
});

test.each([
  "/use-cases/weddings",
  "/styles/watercolor-qr-code",
  "/blog",
  "/blog/are-artistic-qr-codes-scannable",
])("first-time visitors stay on %s", (pathname) => {
  usePathname.mockReturnValue(pathname);
  render(<StoreInitializer user={signedOut}>QR code guide</StoreInitializer>);
  expect(screen.getByText("QR code guide")).toBeVisible();
  expect(signIn).not.toHaveBeenCalled();
});

test("guest sign-in returns to Generate with the style, prompt and attribution intact", async () => {
  usePathname.mockReturnValue("/generate");
  window.history.replaceState(null, "", "/generate?style=watercolor-qr-code&use_case=weddings&prompt=Peonies");

  render(<StoreInitializer user={signedOut}>Generate</StoreInitializer>);
  await waitFor(() => expect(signIn).toHaveBeenCalledWith("anonymous", {
    callbackUrl: window.location.href,
    redirect: true,
  }));
});

test("guest sign-in on Explore keeps the gallery open", async () => {
  usePathname.mockReturnValue("/explore");
  window.history.replaceState(null, "", "/explore");

  render(<StoreInitializer user={signedOut}>Explore</StoreInitializer>);
  await waitFor(() => expect(signIn).toHaveBeenCalledWith("anonymous", {
    callbackUrl: window.location.href,
    redirect: false,
  }));
});
