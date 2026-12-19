// Chart Kit hook: one ECharts instance per element, resized with its box, re-rendered on data or theme change.
import { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import { CustomChart, LineChart, ScatterChart } from "echarts/charts";
import { GridComponent, MarkAreaComponent, MarkLineComponent, TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { useFontsReady, useTheme } from "../design/theme";
import { chartColors, type ChartColors } from "./colors";

// only what coefficient charts need (keeps the single-file panel small)
echarts.use([LineChart, ScatterChart, CustomChart, GridComponent, TooltipComponent, MarkLineComponent, MarkAreaComponent, CanvasRenderer]);

const REPLACE = ["series", "xAxis", "yAxis", "grid"];

export function useEChart(build: (c: ChartColors) => object, deps: unknown[]) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const theme = useTheme();
  const fonts = useFontsReady();   // redraw once the embedded font is in, the canvas does not swap fonts
  useEffect(() => {
    if (!el.current) return;
    chart.current = echarts.init(el.current);
    const ro = new ResizeObserver(() => chart.current?.resize());
    ro.observe(el.current);
    return () => {
      ro.disconnect();
      chart.current?.dispose();
      chart.current = null;
    };
  }, []);
  // Updated in place: the instance is never disposed and re-created while the element stays, and a new
  // option replaces the series / axes / grid of the old one in place (replaceMerge), so a panel re-run does not
  // blank the canvas; the old chart stays on screen until the new numbers arrive.
  useEffect(() => {
    chart.current?.setOption(build(chartColors()) as any, { replaceMerge: REPLACE });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, theme, fonts]);
  return el;
}
