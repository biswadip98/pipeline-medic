import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/app/actions", () => ({ login: vi.fn() }));

async function page(params: Record<string, string>) {
  const { default: LoginPage } = await import("./page");
  render(await LoginPage({ searchParams: Promise.resolve(params) }));
}

describe("the login page", () => {
  it("offers GitHub first and a small token link for development", async () => {
    await page({});
    expect(screen.getByRole("link", { name: "Sign In With GitHub" })).toHaveAttribute(
      "href",
      "/api/auth/github/login",
    );
    expect(screen.getByRole("link", { name: "Use a token (dev only)" })).toHaveAttribute(
      "href",
      "/login?token=1",
    );
    expect(screen.queryByLabelText("API Token")).toBeNull();
  });

  it("shows the token form only after the dev link", async () => {
    await page({ token: "1" });
    expect(screen.getByLabelText("API Token")).toBeInTheDocument();
  });

  it("explains a refused account in fixed words", async () => {
    await page({ error: "refused" });
    expect(screen.getByRole("status")).toHaveTextContent(/not linked/);
  });

  it("never prints text taken from the address", async () => {
    await page({ error: "<img src=x onerror=alert(1)>" });
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });
});
