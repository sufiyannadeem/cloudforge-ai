export function browserSecurityHeaders(nonce: string, production: boolean): Record<string, string> {
  return {
    "Content-Security-Policy": [
      "default-src 'self'", `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${production ? "" : " 'unsafe-eval'"}`,
      // Existing React charts use style attributes; scripts never allow unsafe-inline.
      "style-src 'self' 'unsafe-inline'", "img-src 'self' data: blob:", "font-src 'self'",
      `connect-src 'self'${production ? "" : " ws: wss:"}`, "object-src 'none'", "base-uri 'self'",
      "form-action 'self'", "frame-ancestors 'none'", "frame-src 'none'",
      ...(production ? ["upgrade-insecure-requests"] : []),
    ].join("; "),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    ...(production ? { "Strict-Transport-Security": "max-age=31536000" } : {}),
  };
}
