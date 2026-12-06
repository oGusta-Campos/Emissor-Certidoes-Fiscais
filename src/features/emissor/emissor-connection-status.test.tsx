import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ConnectionStatus } from "./emissor-connection-status";

const props = { label: "API Tri7", connected: true, action: "Credenciais Tri7", enabled: true, active: true, onAction: vi.fn() };
it("supports the keyboard context menu and returns focus on Escape", () => {
  render(<ConnectionStatus {...props} />);
  const trigger = screen.getByRole("button", { name: "API Tri7 conectada" });
  trigger.focus();
  fireEvent.keyDown(trigger, { key: "F10", shiftKey: true });
  expect(screen.getByRole("menuitem")).toHaveFocus();
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  expect(trigger).toHaveFocus();
});
it("closes when clicking elsewhere or hiding the workspace", () => {
  const view = render(<ConnectionStatus {...props} />);
  fireEvent.contextMenu(screen.getByRole("button"));
  fireEvent.pointerDown(document.body);
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  fireEvent.contextMenu(screen.getByRole("button"));
  view.rerender(<ConnectionStatus {...props} active={false} />);
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
});
