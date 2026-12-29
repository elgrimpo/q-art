export default function robots() {
  return {
    rules: {
      userAgent: '*',
      // Google needs public Next.js scripts, styles, fonts, and images to render pages.
      allow: ['/_next/static/', '/_next/image'],
      disallow: ['/api/', '/_next/', '/mycodes', '/profile'],
    },
    sitemap: 'https://www.qr-ai.co/sitemap.xml',
  };
}
