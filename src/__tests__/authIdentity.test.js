/** @jest-environment node */
import { encode } from "next-auth/jwt";
import { getServerSession } from "next-auth/next";
import { authOptions } from "../_utils/authOptions";

jest.mock("server-only", () => ({}));
jest.mock("next-auth/next", () => ({ getServerSession: jest.fn() }));
jest.mock("../_utils/tokenSigning", () => ({ getServiceToken: async () => "service" }));

const { jwt, session, signIn } = authOptions.callbacks;
const secret = "local-fixture";
const guest = { _id: "guest_123", is_guest: true, email: "guest_123@anonymous.com" };

test.each([
  ["anonymous", guest],
  ["email-code", { email: "member@example.test" }],
  ["google", { email: "admin@example.test" }],
])("%s identity survives session updates", async (provider, user) => {
  const token = await jwt({ token: {}, user, account: { provider } });
  const forged = {
    email: "someone@example.test", _id: "other", sub: "other", is_guest: !user.is_guest,
    is_admin: true, role: "admin", credits: 999,
  };
  const updated = await jwt({ token: { ...token }, trigger: "update", session: { user: forged } });
  expect(updated).toEqual(token);
  expect(updated.sub).toBe(user._id || user.email);
  const visible = await session({ session: { user: forged }, token: updated });
  expect(visible.user.email).toBe(user.email);
  expect(visible.user._id).toBe(user._id);
  expect(visible.user.is_admin).toBeUndefined();
  expect(visible.user.role).toBeUndefined();
});

test("member cookies require a new sign-in, legacy guest ownership survives", async () => {
  const member = { email: "member@example.test", is_guest: false };
  const oldMember = await encode({ token: member, secret });
  const oldGuest = await encode({ token: { ...guest, email: member.email, is_admin: true }, secret });
  expect(await authOptions.jwt.decode({ token: oldMember, secret })).toBeNull();
  expect(await authOptions.jwt.decode({ token: oldGuest, secret })).toMatchObject(guest);
  const token = await authOptions.jwt.encode({ token: member, secret });
  expect(await authOptions.jwt.decode({ token, secret })).toMatchObject(member);
});

test("guest identities are unique even in the same millisecond", async () => {
  const now = jest.spyOn(Date, "now").mockReturnValue(123);
  try {
    const authorize = authOptions.providers.find(p => p.options?.id === "anonymous").options.authorize;
    const guests = await Promise.all(Array.from({ length: 10 }, () => authorize()));
    expect(new Set(guests.map(g => g._id)).size).toBe(10);
    guests.forEach(g => expect(g.email).toBe(g._id + "@anonymous.com"));
  } finally { now.mockRestore(); }
});

test.each(["google", "email-code"])("%s transfers only the current guest", async provider => {
  getServerSession.mockResolvedValue({ user: guest });
  const request = jest.spyOn(global, "fetch").mockResolvedValue({ ok: true });
  try {
    const args = { user: { email: "member@example.test" }, account: { provider } };
    if (provider === "google") expect(await signIn(args)).toBe(false);
    expect(await signIn({ ...args, profile: { email_verified: true } })).toBe(true);
    expect(JSON.parse(request.mock.calls[0][1].body).guest_id).toBe(guest._id);
    getServerSession.mockResolvedValue({ user: { ...guest, is_guest: false } });
    await signIn({ ...args, profile: { email_verified: true } });
    expect(JSON.parse(request.mock.calls[1][1].body)).not.toHaveProperty("guest_id");
  } finally { request.mockRestore(); }
});
