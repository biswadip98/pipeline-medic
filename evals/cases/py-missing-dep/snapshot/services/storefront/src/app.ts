import express from "express";

const page = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <title>shoplite</title>
  </head>
  <body>
    <h1>shoplite</h1>
    <p>A tiny demo shop.</p>
  </body>
</html>`;

export const app = express();

app.get("/health", (_req, res) => {
  res.json({ status: "ok" });
});

app.get("/", (_req, res) => {
  res.type("html").send(page);
});
