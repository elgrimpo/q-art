import { decode, encode } from "next-auth/jwt";

// Retire member cookies issued while updates could replace the email.
// Legacy guest IDs were immutable. Carry only that ID across the cutover.
const salt = "qr-ai-session-v2";
export const sessionJwt = {
  encode: (params) => encode({ ...params, salt }),
  async decode(params) {
    try {
      return await decode({ ...params, salt });
    } catch {
      const old = await decode(params);
      if (old?.is_guest !== true || !/^guest_\d+$/.test(old._id)) return null;
      return {
        _id: old._id, sub: old._id, email: old._id + "@anonymous.com",
        name: "Guest User", is_guest: true, credits: 1,
      };
    }
  },
};
