const method = document.querySelector("#id_method");
const category = document.querySelector("#id_utility");
const settings = document.querySelectorAll("[data-method-settings]");
const participants = document.querySelectorAll('input[name="participants"]');
const responsibilities = document.querySelectorAll("select[data-unit]");
const preset = method.querySelector('option[value="auto"]');

function refreshAllocationFields() {
  const custom = category.value.startsWith("type:");
  preset.disabled = custom;
  if (custom && method.value === "auto") method.value = "equal";
  const mixed = method.value === "mixed";
  const selected = new Set([...participants].filter(input => input.checked).map(input => input.value));
  for (const input of responsibilities) {
    const included = selected.has(input.dataset.unit);
    input.closest("div").hidden = !included;
    input.disabled = !included;
  }
  for (const section of settings) {
    const name = section.dataset.methodSettings;
    const percent = document.querySelector(`#id_percent_${name}`);
    const visible = method.value === name || (mixed && percent && Number(percent.value) > 0);
    section.hidden = !visible;
    for (const input of section.querySelectorAll("input")) {
      const row = input.closest("div");
      const used = name === "mixed" || selected.has(input.name.split("_").at(-1));
      row.hidden = !used;
      input.disabled = !visible || !used;
    }
  }
}

method.form.addEventListener("input", refreshAllocationFields);
method.form.addEventListener("change", refreshAllocationFields);
refreshAllocationFields();
