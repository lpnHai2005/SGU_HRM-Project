import { useState } from 'react';
import { Modal, Pressable, ScrollView, View } from 'react-native';
import { AppIcon } from './app-icon';
import { Label, usePalette } from './attendance-ui';

type Precision = 'day' | 'month';
type Mode = Precision | 'year';

const weekdays = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'];
const pad = (value: number) => String(value).padStart(2, '0');
export const calendarToday = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Ho_Chi_Minh' });
export const isoDate = (date: Date) =>
  `${String(date.getFullYear()).padStart(4, '0')}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;

function calendarDate(year: number, month: number, day: number) {
  const date = new Date(2000, 0, 1, 12);
  date.setFullYear(year, month, day);
  return date;
}

function readMonth(value: string) {
  const date = new Date(`${value.slice(0, 7)}-01T12:00:00`);
  return Number.isNaN(date.getTime()) ? new Date(`${calendarToday()}T12:00:00`) : date;
}

interface CalendarPanelProps {
  value: string;
  onChange: (date: string) => void;
  anchor?: string;
  rangeEnd?: string;
  precision?: Precision;
}

export function CalendarPanel({ value, onChange, anchor = value, rangeEnd, precision = 'day' }: CalendarPanelProps) {
  const p = usePalette();
  const [navigation, setNavigation] = useState<{ anchor: string; date: Date; mode: Mode } | null>(null);
  const current = navigation?.anchor === anchor ? navigation : { date: readMonth(anchor), mode: precision };
  const { date, mode } = current;
  const year = date.getFullYear();
  const month = date.getMonth();
  const firstYear = Math.floor((year - 1) / 12) * 12 + 1;
  const lastYear = Math.min(firstYear + 11, 9999);
  const offset = (calendarDate(year, month, 1).getDay() + 6) % 7;
  const today = calendarToday();
  const heading = mode === 'day' ? `Tháng ${month + 1} ${year}` : mode === 'month' ? String(year) : `${firstYear}–${lastYear}`;
  const period = mode === 'day' ? 'Tháng' : mode === 'month' ? 'Năm' : '12 năm';
  const navigate = (next: Date, nextMode = mode) => {
    if (next.getFullYear() >= 1 && next.getFullYear() <= 9999) setNavigation({ anchor, date: next, mode: nextMode });
  };
  const step = (amount: number) => {
    if (mode === 'day') navigate(calendarDate(year, month + amount, 1));
    else navigate(calendarDate(year + amount * (mode === 'year' ? 12 : 1), month, 1));
  };

  const option = (label: string, key: string, onPress: () => void, width: '14.28%' | '33.33%', {
    selected = false, muted = false, inRange = false, disabled = false, accessibilityLabel = label,
  } = {}) => (
    <Pressable
      key={key}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
      accessibilityState={{ selected, disabled }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => ({
        width, height: 43, padding: 2, borderRadius: 7,
        backgroundColor: selected ? p.brand : pressed || inRange ? p.surfaceLow : 'transparent',
        alignItems: 'center', justifyContent: 'center',
      })}
    >
      <Label muted={muted} variant={selected ? 'bold' : 'body'} style={selected ? { color: p.onBrand } : undefined}>
        {label}
      </Label>
    </Pressable>
  );

  return (
    <View style={{ backgroundColor: p.card, borderWidth: 1, borderColor: p.line, borderRadius: 12, padding: 12, gap: 8 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
        {([-1, 0, 1] as const).map(direction => direction === 0 ? (
          mode === 'year' ? <Label key="heading" variant="subtitle">{heading}</Label> : (
            <Pressable
              key="heading"
              accessibilityRole="button"
              accessibilityLabel={`${heading}, chọn ${mode === 'day' ? 'tháng' : 'năm'}`}
              onPress={() => navigate(date, mode === 'day' ? 'month' : 'year')}
              style={({ pressed }) => ({
                minHeight: 40, flex: 1, alignItems: 'center', justifyContent: 'center', borderRadius: 7,
                backgroundColor: pressed ? p.surfaceLow : 'transparent',
              })}
            ><Label variant="subtitle">{heading}</Label></Pressable>
          )
        ) : (
          <Pressable
            key={direction}
            accessibilityRole="button"
            accessibilityLabel={`${period} ${direction < 0 ? 'trước' : 'sau'}`}
            onPress={() => step(direction)}
            style={({ pressed }) => ({
              width: 42, height: 42, borderRadius: 8, borderWidth: 1, borderColor: p.line,
              backgroundColor: pressed ? p.surfaceLow : p.card, alignItems: 'center', justifyContent: 'center',
            })}
          ><AppIcon name={direction < 0 ? 'chevron-back' : 'chevron-forward'} color={p.text} size={18} /></Pressable>
        ))}
      </View>
      {mode === 'day' && (
        <View style={{ flexDirection: 'row' }}>
          {weekdays.map(weekday => <View key={weekday} style={{ flex: 1, alignItems: 'center', paddingVertical: 5 }}>
            <Label variant="caption" muted>{weekday}</Label>
          </View>)}
        </View>
      )}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap' }}>
        {mode === 'day' ? Array.from({ length: 42 }, (_, index) => {
          const day = calendarDate(year, month, index - offset + 1);
          const key = isoDate(day);
          return option(String(day.getDate()), key, () => {
            navigate(calendarDate(day.getFullYear(), day.getMonth(), 1));
            onChange(key);
          }, '14.28%', {
            selected: key === value || key === rangeEnd,
            muted: day.getMonth() !== month,
            inRange: Boolean(rangeEnd && value < key && key < rangeEnd),
            disabled: day.getFullYear() < 1 || day.getFullYear() > 9999,
            accessibilityLabel: day.toLocaleDateString('vi-VN', { day: 'numeric', month: 'long', year: 'numeric' }),
          });
        }) : mode === 'month' ? Array.from({ length: 12 }, (_, index) => {
          const next = calendarDate(year, index, 1);
          const key = isoDate(next).slice(0, 7);
          return option(`Tháng ${index + 1}`, key, () => {
            if (precision === 'month') onChange(key);
            else navigate(next, 'day');
          }, '33.33%', { selected: value.slice(0, 7) === key });
        }) : Array.from({ length: lastYear - firstYear + 1 }, (_, index) => {
          const optionYear = firstYear + index;
          return option(String(optionYear), String(optionYear), () => navigate(calendarDate(optionYear, month, 1), 'month'), '33.33%', {
            selected: Number(value.slice(0, 4)) === optionYear,
          });
        })}
      </View>
      <Pressable
        accessibilityRole="button"
        onPress={() => { navigate(readMonth(today), precision); onChange(precision === 'month' ? today.slice(0, 7) : today); }}
        style={({ pressed }) => ({
          backgroundColor: pressed ? p.surfaceHigh : p.surfaceLow, minHeight: 42, borderRadius: 8,
          alignItems: 'center', justifyContent: 'center',
        })}
      ><Label>{precision === 'month' ? 'Tháng này' : 'Hôm nay'}</Label></Pressable>
    </View>
  );
}

interface CalendarFieldProps {
  value: string;
  onChange: (value: string) => void;
  label?: string;
  hideLabel?: boolean;
  precision?: Precision;
  inline?: boolean;
}

export function CalendarField({
  value, onChange, label = 'Ngày tham chiếu', hideLabel, precision = 'day', inline,
}: CalendarFieldProps) {
  const p = usePalette();
  const [open, setOpen] = useState(false);
  const calendar = <CalendarPanel value={value} precision={precision} onChange={next => { onChange(next); setOpen(false); }} />;
  return (
    <View style={{ gap: 4 }}>
      {!hideLabel && <Label muted>{label}</Label>}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${label}, ${value ? value.split('-').reverse().join('/') : 'chưa chọn'}`}
        accessibilityState={{ expanded: open }}
        onPress={() => setOpen(current => !current)}
        style={({ pressed }) => ({
          minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
          gap: 6, paddingHorizontal: 12, borderRadius: 7, borderWidth: 1, borderColor: p.line,
          backgroundColor: pressed ? p.surfaceLow : p.card,
        })}
      >
        <Label muted={!value}>{value ? value.split('-').reverse().join('/') : precision === 'month' ? 'MM/YYYY' : 'DD/MM/YYYY'}</Label>
        <AppIcon name="calendar-outline" color={p.muted} size={18} />
      </Pressable>
      {open && (inline ? calendar : <Modal visible transparent animationType="fade" onRequestClose={() => setOpen(false)}>
        <View style={{ flex: 1, justifyContent: 'center', alignItems: 'center', padding: 16 }}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Đóng lịch"
            onPress={() => setOpen(false)}
            style={{ position: 'absolute', top: 0, right: 0, bottom: 0, left: 0, backgroundColor: 'rgba(9,9,11,0.5)' }}
          />
          <ScrollView
            accessibilityViewIsModal
            keyboardShouldPersistTaps="handled"
            style={{ width: '100%', maxWidth: 380, maxHeight: '100%', flexGrow: 0 }}
          >
            {calendar}
          </ScrollView>
        </View>
      </Modal>)}
    </View>
  );
}
