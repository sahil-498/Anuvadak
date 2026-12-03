# Portal React shell

From the repository root, run `pnpm --dir web/frontend install --frozen-lockfile`
and `pnpm --dir web/frontend build` before collecting static files. Vite writes
`portal.js` and `portal.css` into `web/static/web/react/`; Django's existing
staticfiles finders and `collectstatic` include that directory. The History
page keeps its Django header until React mounts successfully. This build does
not change the generated application templates or theme assets.

The same build creates `web/static/web/marketing/marketing.js` and `marketing.css` for the public landing and product routes. Django serves them through its existing staticfiles pipeline.
