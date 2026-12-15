import {Platform} from 'react-native';

export const ui={
  paper:'#191A18', bg:'#111210', ink:'#F5F5F0', muted:'#B3B6AB',
  navy:'#232623', navyDark:'#111210', blue:'#D8F1AA', blueLight:'#283126',
  stroke:'#353830', soft:'#1F211E', green:'#D8F1AA', greenBg:'#273321',
  amber:'#EFCE92', amberBg:'#322A1E', weak:'#9EA298',
  inverse:'#191B16', white:'#F3F3EA', black:'#10110F',
} as const;

export const type={
 family:Platform.select({web:'DM Sans, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif',ios:'System',android:'sans-serif',default:'System'}),
} as const;
