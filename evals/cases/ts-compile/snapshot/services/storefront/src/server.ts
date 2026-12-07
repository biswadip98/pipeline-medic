import { app } from "./app.js";

const port: number = process.env.PORT ?? 3000;

const server = app.listen(port, () => {
  console.log(`storefront listening on ${port}`);
});

process.on("SIGTERM", () => server.close());
