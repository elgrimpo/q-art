"use server";
import { getServerSession } from "next-auth";
import { revalidateTag } from "next/cache";
import { authOptions } from "./authOptions";
import { getBackendToken } from "./backendAuth";

const getBaseUrl = () => {
  return process.env.NEXT_PUBLIC_URL || "http://localhost:3000";
};

export const getUserInfo = async () => {
  const session = await getServerSession(authOptions);

  if (session?.user?.is_guest) return session.user;
  if (!session?.user?.email) {
    return { needsAnonymousAuth: true, callbackUrl: getBaseUrl() };
  }

  const token = await getBackendToken();
  const response = await fetch(
    `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/user/info`,
    {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
      redirect: "error",
    }
  );
  if (!response.ok) throw new Error("User info could not be loaded");
  return response.json();
};

export const revalidateUser = async () => {
  "use server";
  revalidateTag("user");
};
