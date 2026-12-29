'use client'

import { useEffect } from 'react'
import { usePathname } from 'next/navigation'
import { useStore } from "../store"
import { signIn, useSession } from "next-auth/react"
import { acquisitionContext } from "../_utils/acquisition"

export function StoreInitializer({ user, children }) {
    const { data: session } = useSession();
    const pathname = usePathname();
    // Mirrors the protected-route middleware. Public landing pages can render
    // and record a consented visit before the visitor opens a protected page.
    const needsGuest = Boolean(pathname?.match(/^\/(?:generate|mycodes|profile|images)(?:\/|$)/));
    
    useEffect(() => {
        if (user?.needsAnonymousAuth) {
            useStore.setState({ user: {} });
            if (!needsGuest) return;
            acquisitionContext();
            signIn("anonymous", {
                callbackUrl: window.location.href,
                redirect: true
            });
        } else {
            useStore.setState({ user });
        }
    }, [user, needsGuest, pathname]);

    // If we have a session but no user, update the store with session user
    useEffect(() => {
        if (session?.user && !user) {
            useStore.setState({ user: session.user });
        }
    }, [session, user]);

    return children;
}
