const examples = [
  ["Find invoice on this page", ["Open Find", "Ctrl + F"], ["Type the search term", "invoice"], ["Go to the first match", "Enter"]],
  ["Open GitHub in a new tab", ["Open a new tab", "Ctrl + T"], ["Type the address", "github.com"], ["Load GitHub", "Enter"]],
  ["Start a note in Notepad", ["Create a document", "Ctrl + N"], ["Write a heading", "Meeting notes"], ["Start a new line", "Enter"]],
];

const controls = document.querySelector(".examples");
const buttons = controls.querySelectorAll("button");
const plan = document.querySelector("#plan");
const request = document.querySelector("#request");
controls.hidden = false;
plan.setAttribute("aria-live", "polite");
plan.setAttribute("aria-atomic", "true");
buttons.forEach((button, index) => {
  button.addEventListener("click", () => {
    const [prompt, ...steps] = examples[index];
    request.textContent = prompt;
    plan.replaceChildren(...steps.map(([action, keys]) => {
      const item = document.createElement("li");
      const key = document.createElement("kbd");
      key.textContent = keys;
      item.append(action, key);
      return item;
    }));
    buttons.forEach(b => b.setAttribute("aria-pressed", String(b === button)));
  });
});

for (const block of document.querySelectorAll(".install pre")) {
  const button = document.createElement("button");
  const canCopy = Boolean(navigator.clipboard?.writeText);
  const label = canCopy ? "Copy commands" : "Select commands";
  button.className = "copy";
  button.type = "button";
  button.textContent = label;
  button.setAttribute("aria-live", "polite");
  block.after(button);
  let reset;
  button.addEventListener("click", async () => {
    if (canCopy) {
      try {
        await navigator.clipboard.writeText(block.textContent.trim());
        button.textContent = "Copied";
        clearTimeout(reset);
        reset = setTimeout(() => { button.textContent = label; }, 2400);
        return;
      } catch {
        // Clipboard access may be denied by the browser or site policy.
      }
    }
    window.getSelection().selectAllChildren(block);
    button.textContent = "Commands selected. Use Copy.";
    clearTimeout(reset);
    reset = setTimeout(() => { button.textContent = label; }, 5000);
  });
}
