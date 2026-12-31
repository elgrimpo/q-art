import "server-only";
import { SignJWT } from "jose";

const getKey = () => new TextEncoder().encode(process.env.BACKEND_JWT_SECRET);
const TTL_SECONDS = 5 * 60;

export const sign = async (claims) => {
  const now = Math.floor(Date.now() / 1000);
  return new SignJWT(claims)
    .setProtectedHeader({ alg: "HS256" })
    .setIssuedAt(now)
    .setExpirationTime(now + TTL_SECONDS)
    .sign(getKey());
};

export const getServiceToken = async () => {
  return sign({ scope: "service" });
};
