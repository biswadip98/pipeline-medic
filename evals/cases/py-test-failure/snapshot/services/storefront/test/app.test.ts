import request from "supertest";
import { describe, expect, it } from "vitest";
import { app } from "../src/app.js";

describe("storefront", () => {
  it("reports health", async () => {
    const response = await request(app).get("/health");
    expect(response.status).toBe(200);
    expect(response.body).toEqual({ status: "ok" });
  });

  it("serves the home page", async () => {
    const response = await request(app).get("/");
    expect(response.status).toBe(200);
    expect(response.type).toBe("text/html");
    expect(response.text).toContain("<h1>shoplite</h1>");
  });
});
