import{u as l,i as e,a as c,b as o,c as f,d as u,e as r,f as $,g as b,h as m,j as d,k as j,l as O,m as g}from"./echarts.128204f2.js";function h(n,t){for(const s of Object.keys(t))t[s]instanceof Object&&Object.assign(t[s],h(n[s],t[s]));return Object.assign(n||{},t),n}function p(n){let t=n.concat();for(let s=0;s<n.length;s++)t[s]=n.slice(0,s+1).reduce(function(a,i){return a+i});return t}l([e,c,o,f,u,r,$,b,m,d,j,O]);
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

function v(n,t){let s=g(n);styleWinterChart(t),s.setOption(t,!0),window.addEventListener("resize",()=>{s&&s.resize()})}export{p as c,v as e,h as m};
