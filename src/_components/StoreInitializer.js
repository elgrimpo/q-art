'use client'

import { useEffect } from 'react'
import { usePathname } from 'next/navigation'
import { useStore } from "../store"
import { signIn, useSession } from "next-auth/react"

export function StoreInitializer({ user, children }) {
    const { data: session } = useSession();
    const pathname = usePathname();
    const isExplore = pathname === "/explore";
    // Let visitors browse guides and landing pages before creating a guest session.
    const skipGuestRedirect = pathname === "/blog" || pathname === "/api/auth/signin" ||
        ["/blog/", "/styles/", "/use-cases/"].some((prefix) => pathname?.startsWith(prefix));

    useEffect(() => {
        if (user?.needsAnonymousAuth) {
            if (skipGuestRedirect) return;
            signIn("anonymous", { 
                callbackUrl: isExplore || pathname === "/generate" ? window.location.href : user.callbackUrl,
                redirect: !isExplore
            });
        } else {
            useStore.setState({ user });
        }
    }, [user, pathname, skipGuestRedirect, isExplore]);

    // Explore establishes its guest session without a page reload.
    useEffect(() => {
        if (session?.user && (!user || (isExplore && user.needsAnonymousAuth))) {
            useStore.setState({ user: session.user });
        }
    }, [session, user, isExplore]);

    return children;
}
