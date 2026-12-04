import "./copy-button.ts";
import type { CopyButton } from "./copy-button.ts";

function mount(attributes: Record<string, string> = {}): CopyButton {
  const element = document.createElement("copy-button");
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
  document.body.append(element);
  return element;
}

function click(element: CopyButton): void {
  element.querySelector("button")?.click();
}

afterEach(() => {
  document.body.replaceChildren();
  vi.useRealTimers();
});

describe("copy-button", () => {
  it("copies the command to the clipboard and says so", async () => {
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    const element = mount({ command: "sudo pacman -Rns google-chrome" });
    expect(element.querySelector(".command")?.textContent).toBe("sudo pacman -Rns google-chrome");
    click(element);
    await vi.waitFor(() => {
      expect(element.querySelector("button")?.nextElementSibling?.getAttribute('aria-label')).toBe('Copied');
    });
    expect(writeText).toHaveBeenCalledWith("sudo pacman -Rns google-chrome");
  });

  it("reports a clipboard failure instead of pretending", async () => {
    vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("denied"));
    const element = mount({ command: "rm x", label: "Copy it" });
    expect(element.querySelector("button")?.getAttribute('aria-label')).toBe('Copy it');
    click(element);
    await vi.waitFor(() => {
      expect(element.querySelector(".copy-status")?.getAttribute('aria-label')).toBe('Copy failed');
    });
  });

  it("does not bubble the click to a selectable parent", () => {
    vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    const onParent = vi.fn();
    document.body.addEventListener("click", onParent);
    click(mount({ command: "x" }));
    document.body.removeEventListener("click", onParent);
    expect(onParent).not.toHaveBeenCalled();
  });

  it("builds long text on click behind a named button without printing it", async () => {
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    const element = document.createElement("copy-button");
    element.build = (): Promise<string> => Promise.resolve("a long prompt");
    element.setAttribute("button-text", "Copy Claude prompt");
    element.setAttribute("show-text", "false");
    document.body.append(element);
    expect(element.querySelector(".command")).toBeNull();
    expect(element.querySelector("button")?.textContent).toBe("Copy Claude prompt");
    click(element);
    await vi.waitFor(() => {
      expect(writeText).toHaveBeenCalledWith("a long prompt");
    });
  });

  it("says so when the build fails", async () => {
    const element = mount({});
    element.build = (): Promise<string> => Promise.reject(new Error("no"));
    document.body.replaceChildren(element);
    click(element);
    await vi.waitFor(() => {
      expect(element.querySelector(".copy-status")?.getAttribute('aria-label')).toBe('Could not load the remove commands');
    });
  });

  it("hides the command with show-text=false and shows a note when there is none", () => {
    expect(mount({ command: "x", "show-text": "false" }).querySelector(".command")).toBeNull();
    const none = mount();
    expect(none.querySelector('span[aria-label="No remove command"]')).not.toBeNull();
    expect(none.querySelector("button")).toBeNull();
  });

  it("removes its spoken message a second after it is said", async () => {
    vi.useFakeTimers();
    vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    const element = mount({ command: "rm x" });
    click(element);
    await vi.waitFor(() => {
      expect(document.querySelector('[role="status"]')).not.toBeNull();
    });
    vi.advanceTimersByTime(1000);
    expect(document.querySelector('[role="status"]')).toBeNull();
  });

  it("copies an empty string when the build hook is withdrawn after the button was drawn", async () => {
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    const element = document.createElement("copy-button");
    element.build = (): Promise<string> => Promise.resolve("x");
    document.body.append(element);
    element.build = null;
    click(element);
    await vi.waitFor(() => {
      expect(writeText).toHaveBeenCalledWith("");
    });
  });

  it("names its icon in one hover word", () => {
    const element = mount({ command: "rm x" });
    expect(element.querySelector("button")?.getAttribute("title")).toBe("Copy");
  });
});
