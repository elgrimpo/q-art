'use client'

import { useEffect } from 'react'
import { usePathname } from 'next/navigation'
import { useStore } from "../store"
import { signIn, useSession } from "next-auth/react"

export function StoreInitializer({ user, children }) {
    const { data: session } = useSession();
    const pathname = usePathname();
    const silentGuest = pathname === "/explore" || pathname?.startsWith("/images/");
    // Public use-case pages stay open for first-time visitors. The sign-in
    // page already handles the guest session when a visitor opens Generate.
    const skipGuestRedirect = pathname?.startsWith("/use-cases/") || pathname === "/api/auth/signin";
    
    useEffect(() => {
        if (user?.needsAnonymousAuth) {
            if (skipGuestRedirect) return;
            signIn("anonymous", { 
                callbackUrl: silentGuest || pathname === "/generate" ? window.location.href : user.callbackUrl,
                redirect: !silentGuest
            });
        } else {
            useStore.setState({ user });
        }
    }, [user, pathname, skipGuestRedirect, silentGuest]);

    // Public artwork establishes its guest session without a page reload.
    useEffect(() => {
        if (session?.user && (!user || (silentGuest && user.needsAnonymousAuth))) {
            useStore.setState({ user: session.user });
        }
    }, [session, user, silentGuest]);

    return children;
}
