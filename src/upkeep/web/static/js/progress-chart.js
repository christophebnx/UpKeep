/*
 * Progress chart (D-068, docs/ui-spec.md "L5 — Progress of an exercise"): for each
 * canvas[data-chart-src], fetches the chart JSON (same origin) and draws it with the vendored
 * Chart.js. Values, labels, tooltip titles and values, axis title, scale, tick step and tooltip
 * text come from the server, already in display units and in French; colours and fonts come
 * from the CSS tokens. Series kinds: line (default), points, bars (a bar chart; a bar whose
 * open[i] is true is drawn hollow), target (a marker per category, no line, D-334); index_axis
 * "y" draws horizontal bars and zero starts the value axis at 0 (N7; not when every value is 0:
 * Chart.js then centres the axis on 0, D-391) and draws its grid line at 0 stronger; lines and markers are drawn above bars (D-403), points over bars with a surface-colour border. Only the ticks of a duration axis are written here, m:ss / h:mm:ss
 * (D-029, formatting only); counts get whole ticks; decimal and count ticks go through number() with the separators of the chart JSON (D-200, formatting only). On success the canvas gets data-chart-state="ready" and data-chart-ms
 * (time since navigation start); on failure the box is hidden again, the server-rendered
 * [data-chart-error] text is shown and the canvas gets data-chart-state="error". No user-facing
 * text, no business rule, no unit conversion here.
 */
(function () {
  "use strict";

  var SHAPES = ["circle", "rectRot", "rect", "triangle", "crossRot", "star"];
  var DARK = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function token(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function pad(number) {
    return (number < 10 ? "0" : "") + number;
  }

  // axis tick: seconds -> "1:35", "1:02:05"; nothing below zero
  function clock(value) {
    var seconds = Math.round(value);
    if (seconds < 0) {
      return "";
    }
    var hours = Math.floor(seconds / 3600);
    var rest = seconds % 3600;
    var tail = pad(rest % 60);
    if (hours) {
      return hours + ":" + pad(Math.floor(rest / 60)) + ":" + tail;
    }
    return Math.floor(rest / 60) + ":" + tail;
  }

  // axis tick: a number as the server writes one (D-200): integer digits grouped by three with
  // data.group from 4 digits, decimals (at most 3) after data.decimal, data.minus before a
  // negative number (U+2212, as the tooltips and tables write it, D-390)
  function number(value, data) {
    var text = (Math.round(Math.abs(value) * 1000) / 1000).toFixed(3).replace(/\.?0+$/, "");
    var parts = text.split(".");
    var whole = parts[0].length < 4 ? parts[0] : parts[0].replace(/\B(?=(\d{3})+$)/g, data.group);
    var sign = value < 0 && Number(text) !== 0 ? data.minus || "-" : "";
    return sign + whole + (parts[1] ? data.decimal + parts[1] : "");
  }

  function valueTicks(data) {
    if (data.scale === "duration") {
      return { stepSize: data.step || undefined, callback: clock };
    }
    var callback = function (value) {
      return number(value, data);
    };
    return data.scale === "count" ? { precision: 0, callback: callback } : { callback: callback };
  }

  function fail(canvas) {
    var box = canvas.closest(".chart");
    var figure = canvas.closest("figure");
    var message = figure ? figure.querySelector("[data-chart-error]") : null;
    if (box) {
      box.hidden = true;
    }
    if (message) {
      message.hidden = false;
    }
    canvas.dataset.chartState = "error";
  }

  function datasets(series, horizontal) {
    var hasBars = series.some(function (item) {
      return item.kind === "bars";
    });
    return series.map(function (item, index) {
      var points = item.kind === "points";
      var bars = item.kind === "bars";
      var target = item.kind === "target";
      return {
        type: bars ? "bar" : "line",
        label: item.label,
        data: item.values,
        pointStyle: target ? "line" : SHAPES[index % SHAPES.length],
        pointRadius: target ? 14 : points ? 5 : 4,
        pointHoverRadius: target ? 14 : points ? 6 : 5,
        pointRotation: target && horizontal ? 90 : 0,
        borderWidth: 2,
        texts: item.texts,
        open: item.open,
        overBars: points && hasBars,
        showLine: !points && !target,
        spanGaps: item.gaps !== true,
        order: bars ? 1 : 0,
        colourIndex: (index % SHAPES.length) + 1
      };
    });
  }

  // a bar of a day not marked complete: transparent fill, the series colour as its border
  function fills(dataset, colour) {
    if (!dataset.open) {
      return colour;
    }
    return dataset.open.map(function (hollow) {
      return hollow ? "transparent" : colour;
    });
  }

  // the value axis grid: a stronger line at 0 (D-403)
  function zeroLine(muted, divider) {
    return function (context) {
      return context.tick && context.tick.value === 0 ? muted : divider;
    };
  }

  function paint(chart, data) {
    var muted = token("--color-muted");
    var divider = token("--color-divider");
    chart.data.datasets.forEach(function (dataset) {
      var colour = token("--chart-" + dataset.colourIndex);
      // a point over a bar is ringed with the surface colour to stand out from it
      dataset.borderColor = dataset.overBars ? token("--color-surface") : colour;
      dataset.backgroundColor = fills(dataset, colour);
    });
    ["x", "y"].forEach(function (axis) {
      var scale = chart.options.scales[axis];
      scale.ticks.color = muted;
      scale.grid.color = divider;
      scale.border = { color: divider };
      scale.title.color = muted;
    });
    if (data.zero) {
      var valueAxis = data.index_axis === "y" ? "x" : "y";
      chart.options.scales[valueAxis].grid.color = zeroLine(muted, divider);
    }
    var tooltip = chart.options.plugins.tooltip;
    tooltip.backgroundColor = token("--color-surface");
    tooltip.titleColor = token("--color-text");
    tooltip.bodyColor = token("--color-text");
    tooltip.borderColor = token("--color-border");
  }

  // a value other than 0 or none in some series: else the axis stays centred on 0 (D-391)
  function anyValue(series) {
    return series.some(function (item) {
      return item.values.some(function (value) {
        return value !== null && value !== 0;
      });
    });
  }

  function draw(canvas, data) {
    var box = canvas.closest(".chart");
    var style = getComputedStyle(box);
    Chart.defaults.font.family = style.fontFamily;
    Chart.defaults.font.size = parseFloat(style.fontSize);
    var horizontal = data.index_axis === "y";
    var bars = data.series.some(function (item) {
      return item.kind === "bars";
    });
    var valueAxis = {
      ticks: valueTicks(data),
      grid: {},
      beginAtZero: Boolean(data.zero) && anyValue(data.series),
      title: { display: true, text: data.axis }
    };
    var indexAxis = {
      ticks: { autoSkip: true, autoSkipPadding: 12, maxRotation: 0 },
      grid: {},
      title: { display: false }
    };
    var chart = new Chart(canvas, {
      type: bars ? "bar" : "line",
      data: { labels: data.labels, datasets: datasets(data.series, horizontal) },
      options: {
        indexAxis: horizontal ? "y" : "x",
        animation: false,
        responsive: true,
        maintainAspectRatio: false,
        locale: document.documentElement.lang || undefined,
        interaction: { mode: "index", intersect: false, axis: horizontal ? "y" : "x" },
        plugins: {
          legend: { display: false },
          tooltip: {
            borderWidth: 1,
            usePointStyle: true,
            callbacks: {
              title: function (items) {
                return items.length && data.titles ? data.titles[items[0].dataIndex] : "";
              },
              label: function (context) {
                return data.tooltip
                  .replace("{label}", context.dataset.label)
                  .replace("{value}", context.dataset.texts[context.dataIndex]);
              }
            }
          }
        },
        scales: horizontal ? { x: valueAxis, y: indexAxis } : { x: indexAxis, y: valueAxis }
      }
    });
    paint(chart, data);
    chart.update();
    if (DARK && DARK.addEventListener) {
      DARK.addEventListener("change", function () {
        paint(chart, data);
        chart.update();
      });
    }
  }

  function start(canvas) {
    if (canvas.dataset.chartState) {
      return;
    }
    canvas.dataset.chartState = "loading";
    var box = canvas.closest(".chart");
    if (box) {
      box.hidden = false;
    }
    if (typeof window.Chart === "undefined") {
      fail(canvas);
      return;
    }
    fetch(canvas.dataset.chartSrc, { headers: { Accept: "application/json" } })
      .then(function (response) {
        if (!response.ok) {
          throw new Error(String(response.status));
        }
        return response.json();
      })
      .then(function (data) {
        draw(canvas, data);
        canvas.dataset.chartState = "ready";
        canvas.dataset.chartMs = String(Math.round(performance.now()));
      })
      .catch(function () {
        fail(canvas);
      });
  }

  function startIn(root) {
    if (root.matches && root.matches("canvas[data-chart-src]")) {
      start(root);
    }
    if (root.querySelectorAll) {
      root.querySelectorAll("canvas[data-chart-src]").forEach(start);
    }
  }

  startIn(document);
  // A canvas swapped in by htmx (the goal page's balance section after a status change, R5).
  document.addEventListener("htmx:load", function (event) {
    startIn(event.detail.elt);
  });
})();
