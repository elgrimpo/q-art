import { getToken } from 'next-auth/jwt';
import { NextResponse } from 'next/server';
import { CONSENT_COOKIE, ENTRY_COOKIE, acquisitionFromEntry, creatorPage } from './_utils/acquisitionRules';

function redirectWithAcquisition(request, target, status, landingPath) {
  const response = NextResponse.redirect(target, status);
  response.headers.set('Cache-Control', 'private, no-store');
  if (
    request.cookies.get(CONSENT_COOKIE)?.value !== 'granted' ||
    request.cookies.has(ENTRY_COOKIE) ||
    request.headers.get('sec-fetch-mode') !== 'navigate'
  ) return response;

  const url = new URL(request.url);
  const snapshot = acquisitionFromEntry(url, request.headers.get('referer'), {
    navigationKnown: true,
    directConfirmed: request.headers.get('sec-fetch-site') === 'none',
    continuation: url.pathname.startsWith('/images/') &&
      (url.searchParams.has('stripe_session_id') || url.searchParams.get('canceled') === 'true'),
  });
  response.cookies.set(ENTRY_COOKIE, JSON.stringify({
    destination: creatorPage(landingPath), snapshot,
  }), { path: '/', maxAge: 120, sameSite: 'lax', secure: url.protocol === 'https:' });
  return response;
}

export async function middleware(request) {
  const pathname = request.nextUrl.pathname;
  if (pathname === '/' || pathname === '/gallery') {
    const target = new URL(request.url);
    target.pathname = pathname === '/' ? '/generate' : '/explore';
    return redirectWithAcquisition(request, target, 308, target.pathname);
  }

  const token = await getToken({ req: request, secret: process.env.NEXTAUTH_SECRET });

  // Protected pages need a signed-in or guest session.
  if (!token) {
    const signInUrl = new URL('/api/auth/signin', request.url);
    signInUrl.searchParams.set('callbackUrl', request.url);
    signInUrl.searchParams.set('anonymous', 'true');

    return redirectWithAcquisition(request, signInUrl, 307, pathname);
  }

  return NextResponse.next();
}

// The two permanent redirects are public. Only the remaining routes require a session.
export const config = {
  matcher: [
    '/',
    '/gallery',
    '/generate',
    '/mycodes',
    '/mycodes/:path*',
    '/profile',
    '/profile/:path*',
    '/images/:path*',
  ],
};
