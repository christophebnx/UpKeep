/* Audio upload (docs/ui-spec.md "A2b — Upload", D-206): reads the chosen file as base64 and adds
   `audio_base64` and `media_type` to the JSON body of the upload form. No French text, no business
   rule: the texts are data attributes of the form, the server stays the authority. */
(function () {
  "use strict";

  var state = { data: "", type: "" };

  function form() {
    return document.getElementById("dictee-formulaire");
  }

  function setPhase(root, phase) {
    root.setAttribute("data-phase", phase);
    var status = document.getElementById("dictee-etat");
    var bar = document.getElementById("dictee-progres");
    var key = { read: "textRead", send: "textSend", wait: "textWait" }[phase];
    status.textContent = key ? root.dataset[key] || "" : "";
    bar.hidden = !key;
    if (phase === "wait") {
      bar.removeAttribute("value");
    }
  }

  function setProgress(fraction) {
    var bar = document.getElementById("dictee-progres");
    bar.max = 100;
    bar.value = Math.round(fraction * 100);
  }

  function fieldError(root, input, text) {
    var id = input.id + "-erreur";
    var node = document.getElementById(id);
    if (!node) {
      node = document.createElement("p");
      node.id = id;
      node.className = "field__error";
      input.insertAdjacentElement("afterend", node);
    }
    node.textContent = text;
    input.setAttribute("aria-invalid", "true");
    input.setAttribute("aria-describedby", id);
  }

  function clearError(input) {
    var node = document.getElementById(input.id + "-erreur");
    if (node) {
      node.remove();
    }
    input.removeAttribute("aria-invalid");
  }

  function describe(root, file) {
    var output = document.getElementById("dictee-nom");
    var size = new Intl.NumberFormat(document.documentElement.lang || undefined, {
      maximumFractionDigits: 1,
    }).format(file.size / 1048576);
    output.textContent = (root.dataset.textSize || "{name} {size}")
      .replace("{name}", file.name)
      .replace("{size}", size);
  }

  function reset(root, input) {
    state = { data: "", type: "" };
    document.getElementById("dictee-envoi").disabled = true;
    setPhase(root, "idle");
    document.getElementById("dictee-nom").textContent = "";
    if (input) {
      input.value = "";
    }
  }

  function onChange(event) {
    var input = event.target;
    var root = form();
    clearError(input);
    var file = input.files && input.files[0];
    reset(root, null);
    if (!file) {
      return;
    }
    if (file.size > Number(root.dataset.maxBytes)) {
      fieldError(root, input, root.dataset.tooLarge);
      input.value = "";
      input.focus();
      return;
    }
    describe(root, file);
    var reader = new FileReader();
    setPhase(root, "read");
    setProgress(0);
    reader.onprogress = function (progress) {
      if (progress.lengthComputable) {
        setProgress(progress.loaded / progress.total);
      }
    };
    reader.onerror = function () {
      setPhase(root, "idle");
      fieldError(root, input, root.dataset.unreadable);
    };
    reader.onload = function () {
      var result = String(reader.result);
      state = { data: result.slice(result.indexOf(",") + 1), type: file.type || "" };
      setPhase(root, "ready");
      document.getElementById("dictee-envoi").disabled = false;
    };
    reader.readAsDataURL(file);
  }

  document.addEventListener("change", function (event) {
    if (event.target.matches && event.target.matches("input[type=file][data-audio-upload]")) {
      onChange(event);
    }
  });

  document.addEventListener("htmx:configRequest", function (event) {
    var root = form();
    if (root && event.detail.elt === root) {
      event.detail.parameters["audio_base64"] = state.data;
      event.detail.parameters["media_type"] = state.type;
    }
  });

  document.addEventListener("htmx:beforeRequest", function (event) {
    var root = form();
    if (root && event.detail.elt === root) {
      setPhase(root, "send");
      setProgress(0);
    }
  });

  document.addEventListener("htmx:xhr:progress", function (event) {
    var root = form();
    if (!root || !event.detail.lengthComputable) {
      return;
    }
    if (event.detail.loaded >= event.detail.total) {
      setPhase(root, "wait");
    } else {
      setProgress(event.detail.loaded / event.detail.total);
    }
  });

  ["htmx:responseError", "htmx:sendError", "htmx:timeout"].forEach(function (name) {
    document.addEventListener(name, function () {
      var root = form();
      if (root) {
        reset(root, document.getElementById("dictee-fichier"));
      }
    });
  });
})();
