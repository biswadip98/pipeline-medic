import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { WhoAmI } from "@/components/who-am-i";

describe("WhoAmI", () => {
  it("shows name, role and GitHub", () => {
    render(<WhoAmI me={{ name: "jetha", role: "approver", via: "github" }} />);
    expect(screen.getByTestId("who-am-i")).toHaveTextContent("jetha · approver · via GitHub");
  });

  it("shows a token sign-in as such", () => {
    render(<WhoAmI me={{ name: "bagha", role: "investigator", via: "token" }} />);
    expect(screen.getByTestId("who-am-i")).toHaveTextContent("bagha · investigator · via token");
  });
});
