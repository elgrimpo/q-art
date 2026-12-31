import "server-only";
import { randomUUID } from "node:crypto";
import { sessionJwt } from "./sessionJwt";
import GoogleProvider from "next-auth/providers/google";
import CredentialsProvider from "next-auth/providers/credentials";
import { getServerSession } from "next-auth/next";
import { getServiceToken } from "./tokenSigning";

export const authOptions = {
  jwt: sessionJwt,
  providers: [
    GoogleProvider({
      clientId: process.env.GOOGLE_CLIENT_ID,
      clientSecret: process.env.GOOGLE_CLIENT_SECRET,
      authorization: {
        params: {
          prompt: "select_account",
        },
      },
    }),
    CredentialsProvider({
      id: "anonymous",
      name: "Anonymous",
      credentials: {},
      async authorize() {
        const id = `guest_${randomUUID()}`;
        return {
          id, _id: id,
          name: "Guest User",
          email: `${id}@anonymous.com`,
          is_guest: true,
          credits: 1,
        };
      },
    }),
    CredentialsProvider({
      id: "email-code",
      name: "Email",
      credentials: {
        email: { label: "Email", type: "email" },
        code: { label: "Code", type: "text" },
      },
      async authorize(credentials) {
        const email = credentials?.email?.trim().toLowerCase();
        const code = credentials?.code;
        if (!email || !code) return null;

        try {
          const res = await fetch(
            `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/user/verify-code`,
            {
              method: "POST",
              headers: {
                "Content-Type": "application/json",
                Authorization: `Bearer ${await getServiceToken()}`,
              },
              body: JSON.stringify({ email, code }),
            }
          );
          if (!res.ok) return null;            // invalid/expired → sign-in fails
          const data = await res.json();
          return { email, name: data.name, is_guest: false };
        } catch (err) {
          console.error("email-code authorize error:", err);
          return null;
        }
      },
    }),
  ],

  callbacks: {
    async jwt({ token, user, account }) {
      // Only sign-in supplies a provider and a verified user. Never merge
      // useSession().update() data into identity or authorization claims.
      if (!account || !user) return token;
      const guest = account.provider === "anonymous";
      return {
        sub: guest ? user._id : user.email,
        email: user.email,
        name: user.name,
        picture: user.image,
        is_guest: guest,
        ...(guest && { _id: user._id, credits: user.credits }),
      };
    },

    async session({ session, token }) {
      session.user = {
        name: token.name,
        image: token.picture,
        email: token.email,
        is_guest: token.is_guest,
        ...(token.is_guest && { _id: token._id, credits: token.credits }),
      };
      return session;
    },

    async signIn({ user, account, profile }) {
      const session = await getServerSession(authOptions);

      const isGoogle = account?.provider === "google";
      const isEmailCode = account?.provider === "email-code";

      if (isGoogle && profile?.email_verified !== true) return false;
      if (isGoogle || isEmailCode) {
        const url = `${process.env.NEXT_PUBLIC_BACKEND_URL}/api/user/auth`;
        const authProvider = isGoogle
          ? { provider: "google", providerId: account.providerAccountId }
          : { provider: "email", providerId: user.email };

        const userData = {
          name: user.name,
          email: user.email,
          auth_providers: [authProvider],
          guest_id: session?.user?.is_guest ? session.user._id : undefined,
        };

        try {
          const serviceToken = await getServiceToken();
          const response = await fetch(url, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              Authorization: `Bearer ${serviceToken}`,
            },
            body: JSON.stringify(userData),
          });

          if (!response.ok) {
            console.error("Failed to authenticate user:", response.status);
            return false;
          }
          return true;
        } catch (error) {
          console.error("Error authenticating user:", error);
          return false;
        }
      }

      return true;
    },
  },

  pages: {
    signIn: '/api/auth/signin',
  },

  session: {
    strategy: "jwt",
    maxAge: 30 * 24 * 60 * 60, // 30 days
  },

  debug: process.env.NODE_ENV === 'development',
};
