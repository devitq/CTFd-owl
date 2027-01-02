import * as echarts from "echarts/core";
import { LineChart } from "echarts/charts";
import {
  TitleComponent,
  TooltipComponent,
  GridComponent,
  DatasetComponent,
  TransformComponent,
  LegendComponent,
  ToolboxComponent,
  DataZoomComponent,
} from "echarts/components";
// Features like Universal Transition and Label Layout
import { LabelLayout, UniversalTransition } from "echarts/features";
// Import the Canvas renderer
// Note that introducing the CanvasRenderer or SVGRenderer is a required step
import { CanvasRenderer } from "echarts/renderers";

// Register the required components
echarts.use([
  LineChart,
  TitleComponent,
  TooltipComponent,
  GridComponent,
  DatasetComponent,
  TransformComponent,
  LegendComponent,
  ToolboxComponent,
  DataZoomComponent,
  LabelLayout,
  UniversalTransition,
  CanvasRenderer,
]);

function styleWinterChart(option) {
  const white = { color: "#fff" };
  option.textStyle = { ...option.textStyle, ...white };
  option.grid = { top: 88, bottom: 82, ...option.grid };
  option.title.textStyle = white;
  option.legend.textStyle = white;
  option.legend.pageTextStyle = white;
  option.legend.pageIconColor = "#fff";
  option.toolbox.iconStyle = { borderColor: "#fff" };
  option.tooltip.backgroundColor = "#132337";
  option.tooltip.textStyle = white;
  for (const axis of [...option.xAxis, ...option.yAxis]) {
    axis.axisLabel = { ...axis.axisLabel, ...white };
    axis.nameTextStyle = white;
    axis.splitLine = { lineStyle: { color: "#45637e" } };
  }
  for (const slider of option.dataZoom) slider.textStyle = white;
  for (const series of option.series) {
    const label = series.label?.normal ?? series.label;
    if (label) Object.assign(label, white, { textBorderColor: "#101725", textBorderWidth: 3 });
  }
}

export function embed(target, option) {
  let chart = echarts.init(target);

  // https://echarts.apache.org/en/api.html#echartsInstance.setOption
  // https://github.com/apache/echarts/issues/6202#issuecomment-315054637
  // https://stackoverflow.com/a/72211534
  styleWinterChart(option);
  chart.setOption(option, true);

  window.addEventListener("resize", () => {
    if (chart) {
      chart.resize();
    }
  });
}
