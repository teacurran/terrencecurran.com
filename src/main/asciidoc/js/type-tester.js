// The type tester on each typeface page.  Finds every
// <div class="type-tester" data-font="/fonts/x.woff2" data-name="X"> and
// builds an editable sample with a size slider.  No dependencies.
(function () {
  var DEFAULT_TEXT = "The quick brown fox jumps over the lazy dog";
  var SIZES = [24, 32, 48, 64, 96, 128];
  var DEFAULT_INDEX = 3;

  document.querySelectorAll(".type-tester[data-font]").forEach(function (root, i) {
    var family = "tester-" + i;
    var controls = document.createElement("div");
    controls.className = "type-tester-controls";

    var label = document.createElement("label");
    label.className = "type-tester-size";
    var range = document.createElement("input");
    range.type = "range";
    range.min = 0;
    range.max = SIZES.length - 1;
    range.value = DEFAULT_INDEX;
    range.setAttribute("aria-label", "Sample size");
    var readout = document.createElement("span");
    label.append(range, readout);

    var reset = document.createElement("button");
    reset.type = "button";
    reset.className = "type-tester-reset";
    reset.textContent = "Reset";
    controls.append(label, reset);

    var sample = document.createElement("div");
    sample.className = "type-tester-input";
    sample.contentEditable = "true";
    sample.spellcheck = false;
    sample.setAttribute("aria-label", "Sample text in " + (root.dataset.name || "this typeface"));
    sample.textContent = DEFAULT_TEXT;
    sample.style.opacity = "0.3";

    function resize() {
      var px = SIZES[Number(range.value)];
      sample.style.fontSize = px + "px";
      readout.textContent = px + "px";
    }
    range.addEventListener("input", resize);
    reset.addEventListener("click", function () {
      sample.textContent = DEFAULT_TEXT;
      range.value = DEFAULT_INDEX;
      resize();
    });
    resize();

    root.append(controls, sample);

    new FontFace(family, "url(" + root.dataset.font + ")").load().then(function (face) {
      document.fonts.add(face);
      sample.style.fontFamily = '"' + family + '", serif';
      sample.style.opacity = "1";
    }).catch(function () { /* leave the fallback face, dimmed */ });
  });
})();
