import { DatePicker } from './DatePicker'

interface MonthPickerProps {
  value: string
  onChange: (value: string) => void
  label?: string
  inline?: boolean
}

export function MonthPicker({ value, onChange, label = 'Chọn tháng', inline = false }: MonthPickerProps) {
  return <DatePicker
    label={label}
    precision="month"
    className={inline ? 'month-picker month-picker-inline' : 'month-picker'}
    value={value}
    onChange={month => { if (month) onChange(month) }}
  />
}
