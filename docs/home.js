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

if (navigator.clipboard?.writeText) {
  for (const block of document.querySelectorAll("pre")) {
    const button = document.createElement("button");
    button.className = "copy";
    button.textContent = "Copy commands";
    block.after(button);
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(block.textContent.trim());
        button.textContent = "Copied";
      } catch {
        button.textContent = "Select and copy the commands above";
      }
      setTimeout(() => { button.textContent = "Copy commands"; }, 2400);
    });
  }
}
