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

test.each(["/use-cases/weddings", "/pricing", "/styles/ghibli-qr-code", "/privacy"])(
  "first-time visitors stay on the public page %s", (path) => {
  usePathname.mockReturnValue(path);
  render(<StoreInitializer user={signedOut}>Wedding QR codes</StoreInitializer>);
  expect(screen.getByText("Wedding QR codes")).toBeVisible();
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
