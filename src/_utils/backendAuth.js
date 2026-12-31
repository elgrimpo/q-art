import "server-only";
import { sign } from "./tokenSigning";
import { getServerSession } from "next-auth";
import { authOptions } from "./authOptions";

export const getBackendToken = async () => {
  const session = await getServerSession(authOptions);
  if (!session?.user) return null;

  const isGuest = !!session.user.is_guest;
  return sign({
    sub: isGuest ? session.user._id : session.user.email,
    email: session.user.email,
    is_guest: isGuest,
    scope: "user",
  });
};
