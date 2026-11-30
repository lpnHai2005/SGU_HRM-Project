import { Icons } from './Icons'
import { useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import './DatePicker.css'

type Precision = 'day' | 'month'
type CalendarView = 'day' | 'month' | 'year'

const weekdays = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN']
const pad = (value: number) => String(value).padStart(2, '0')

function calendarDate(year: number, month: number, day: number) {
  const date = new Date(2000, 0, 1, 12)
  date.setFullYear(year, month, day)
  return date
}

function localDate(date: Date) {
  return `${String(date.getFullYear()).padStart(4, '0')}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function parseInput(text: string, precision: Precision) {
  const parts = text.trim().split(/[/\-]/)
  if (parts[0]?.length !== 4) parts.reverse()
  const value = parts.join('-')
  const pattern = precision === 'month' ? /^\d{4}-\d{2}$/ : /^\d{4}-\d{2}-\d{2}$/
  if (!pattern.test(value) || value.startsWith('0000')) return ''
  const dayValue = precision === 'month' ? `${value}-01` : value
  const date = new Date(`${dayValue}T12:00:00`)
  return !Number.isNaN(date.getTime()) && localDate(date) === dayValue ? value : ''
}

interface DatePickerProps {
  value: string
  onChange: (value: string) => void
  label: string
  disabled?: boolean
  required?: boolean
  error?: string
  rangeError?: string
  min?: string
  max?: string
  precision?: Precision
  editable?: boolean
  hideLabel?: boolean
  className?: string
  inputClassName?: string
}

export function DatePicker({
  value, onChange, label, disabled = false, required, error, rangeError, min, max, precision = 'day', editable = false,
  hideLabel, className, inputClassName,
}: DatePickerProps) {
  const pickerRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const popoverRef = useRef<HTMLDivElement>(null)
  const headingRef = useRef<HTMLButtonElement>(null)
  const focusCalendar = useRef(false)
  const inputId = useId()
  const [open, setOpen] = useState(false)
  const [view, setView] = useState<CalendarView>(precision)
  const [visibleMonth, setVisibleMonth] = useState(() => new Date())
  const [position, setPosition] = useState({ top: 0, left: 0 })
  const [draft, setDraft] = useState<{ text: string; value: string } | null>(null)

  const activeDraft = draft?.value === value ? draft : null
  const displayValue = activeDraft?.text ?? value.split('-').reverse().join('/')
  const today = localDate(new Date()).slice(0, precision === 'month' ? 7 : 10)
  const year = visibleMonth.getFullYear()
  const month = visibleMonth.getMonth()
  const firstYear = Math.floor((year - 1) / 12) * 12 + 1
  const lastYear = Math.min(9999, firstYear + 11)
  const isOutsideRange = (first: string, last = first) => Boolean((min && last < min) || (max && first > max))
  const parsed = parseInput(displayValue, precision)
  const outsideRange = Boolean(parsed && isOutsideRange(parsed))
  const rangeMessage = outsideRange ? rangeError : undefined
  const fieldError = error || rangeMessage

  useLayoutEffect(() => {
    const invalid = displayValue && (!parsed || outsideRange)
    const invalidInputMessage = precision === 'month' ? 'Vui lòng nhập tháng hợp lệ.' : 'Vui lòng nhập ngày hợp lệ.'
    inputRef.current?.setCustomValidity(invalid ? rangeMessage || invalidInputMessage : '')
    if (activeDraft && parsed && !invalid) {
      setDraft(null)
      onChange(parsed)
    }
  }, [activeDraft, displayValue, onChange, outsideRange, parsed, precision, rangeMessage])

  useLayoutEffect(() => {
    if (!open || disabled) return
    const updatePosition = () => {
      const rect = inputRef.current?.getBoundingClientRect()
      const popover = popoverRef.current
      if (!rect || !popover) return
      const { offsetWidth: width, offsetHeight: height } = popover
      const spaceBelow = window.innerHeight - rect.bottom
      setPosition({
        top: Math.max(8, Math.min(window.innerHeight - height - 8,
          spaceBelow >= height + 8 || spaceBelow >= rect.top ? rect.bottom + 6 : rect.top - height - 6)),
        left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
      })
    }
    updatePosition()
    if (focusCalendar.current) {
      const focusTarget = headingRef.current || popoverRef.current?.querySelector('button')
      focusTarget?.focus({ preventScroll: true })
      focusCalendar.current = false
    }
    const closeOnOutside = (event: PointerEvent) => {
      if (event.target instanceof Node
        && !pickerRef.current?.contains(event.target)
        && !popoverRef.current?.contains(event.target)) setOpen(false)
    }
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        setOpen(false)
        inputRef.current?.focus({ preventScroll: true })
      }
    }
    document.addEventListener('pointerdown', closeOnOutside)
    document.addEventListener('keydown', closeOnEscape, true)
    window.addEventListener('resize', updatePosition)
    window.addEventListener('scroll', updatePosition, true)
    return () => {
      document.removeEventListener('pointerdown', closeOnOutside)
      document.removeEventListener('keydown', closeOnEscape, true)
      window.removeEventListener('resize', updatePosition)
      window.removeEventListener('scroll', updatePosition, true)
    }
  }, [open, disabled, view, visibleMonth])

  const openCalendar = (moveFocus: boolean) => {
    if (open) {
      if (moveFocus) headingRef.current?.focus({ preventScroll: true })
      return
    }
    const initial = value || (min && today < min ? min : max && today > max ? max : today)
    const date = new Date(`${initial.slice(0, 7)}-01T12:00:00`)
    setVisibleMonth(Number.isNaN(date.getTime()) ? new Date() : date)
    setView(precision)
    focusCalendar.current = moveFocus
    setOpen(true)
  }

  const select = (next: string) => {
    setDraft(null)
    onChange(next)
    setOpen(false)
    inputRef.current?.focus({ preventScroll: true })
  }

  const move = (step: number) => {
    const target = view === 'day' ? calendarDate(year, month + step, 1)
      : calendarDate(year + step * (view === 'year' ? 12 : 1), month, 1)
    if (target.getFullYear() >= 1 && target.getFullYear() <= 9999) setVisibleMonth(target)
  }

  const firstOfMonth = calendarDate(year, month, 1)
  const mondayOffset = (firstOfMonth.getDay() + 6) % 7
  const monthLabel = `Tháng ${month + 1} ${year}`
  const period = view === 'day' ? 'Tháng' : view === 'month' ? 'Năm' : '12 năm'
  const dialogLabel = label.toLowerCase().startsWith('chọn ') ? label : `Chọn ${label.toLowerCase()}`

  return (
    <div className={`work-date-field${hideLabel ? '' : ' form-group'}${className ? ` ${className}` : ''}`} ref={pickerRef}>
      {!hideLabel && <label className="form-label" htmlFor={inputId}>{label}{required && <span className="work-date-required"> *</span>}</label>}
      <div className="work-date-input-wrap">
        <input
          ref={inputRef}
          id={inputId}
          className={inputClassName || 'form-input'}
          type="text"
          value={displayValue}
          placeholder={precision === 'month' ? 'MM/YYYY' : 'DD/MM/YYYY'}
          readOnly={!editable}
          disabled={disabled}
          required={required}
          autoComplete="off"
          aria-label={hideLabel ? label : undefined}
          aria-haspopup="dialog"
          aria-expanded={open && !disabled}
          aria-controls={open && !disabled ? `${inputId}-calendar` : undefined}
          aria-invalid={fieldError ? true : undefined}
          aria-describedby={fieldError ? `${inputId}-error` : undefined}
          onClick={() => openCalendar(false)}
          onChange={event => {
            const text = event.target.value
            const next = parseInput(text, precision)
            if (!text || (next && !isOutsideRange(next))) {
              setDraft(null)
              onChange(next)
            } else {
              setDraft({ text, value })
            }
            setOpen(false)
          }}
          onKeyDown={event => {
            if ((event.altKey && event.key === 'ArrowDown') || (!editable && (event.key === 'Enter' || event.key === ' '))) {
              event.preventDefault()
              openCalendar(true)
            }
          }}
        />
        <button
          type="button"
          className="work-date-trigger"
          aria-label={dialogLabel}
          aria-haspopup="dialog"
          aria-expanded={open && !disabled}
          disabled={disabled}
          onClick={() => open ? setOpen(false) : openCalendar(true)}
        >
          {Icons.calendar}
        </button>
      </div>
      {open && !disabled && createPortal(
        <div id={`${inputId}-calendar`} ref={popoverRef} className="work-date-popover" style={position} role="dialog" aria-label={dialogLabel}>
          <div className="work-date-calendar-header">
            <button type="button" className="work-date-nav" aria-label={`${period} trước`} onClick={() => move(-1)}>{Icons.chevronLeft}</button>
            {view === 'year' ? <strong>{firstYear}–{lastYear}</strong> : (
              <button
                ref={headingRef}
                type="button"
                className="work-date-heading"
                title={view === 'day' ? 'Chọn tháng' : 'Chọn năm'}
                aria-label={view === 'day' ? `${monthLabel}, chọn tháng` : `${year}, chọn năm`}
                onClick={() => {
                  focusCalendar.current = true
                  setView(view === 'day' ? 'month' : 'year')
                }}
              >
                {view === 'day' ? monthLabel : year}
              </button>
            )}
            <button type="button" className="work-date-nav" aria-label={`${period} sau`} onClick={() => move(1)}>{Icons.chevronRight}</button>
          </div>
          {view === 'day' && (
            <div className="work-date-calendar-grid">
              {weekdays.map(weekday => <span key={weekday} className="work-date-weekday">{weekday}</span>)}
              {Array.from({ length: 42 }, (_, index) => {
                const day = calendarDate(year, month, index - mondayOffset + 1)
                const key = localDate(day)
                return <button
                  key={key}
                  type="button"
                  className={`work-date-day${key === value ? ' selected' : ''}${day.getMonth() !== month ? ' outside-month' : ''}`}
                  aria-pressed={key === value}
                  aria-current={key === today ? 'date' : undefined}
                  aria-label={day.toLocaleDateString('vi-VN', { day: 'numeric', month: 'long', year: 'numeric' })}
                  disabled={day.getFullYear() < 1 || day.getFullYear() > 9999 || isOutsideRange(key)}
                  onClick={() => select(key)}
                >{day.getDate()}</button>
              })}
            </div>
          )}
          {view !== 'day' && (
            <div className="work-date-period-grid" role="group" aria-label={view === 'month' ? 'Chọn tháng' : 'Chọn năm'}>
              {view === 'month' ? Array.from({ length: 12 }, (_, index) => {
                const key = localDate(calendarDate(year, index, 1)).slice(0, 7)
                const last = localDate(calendarDate(year, index + 1, 0))
                return <button
                  key={key}
                  type="button"
                  className={`work-date-period${value.slice(0, 7) === key ? ' selected' : ''}`}
                  aria-pressed={value.slice(0, 7) === key}
                  disabled={precision === 'month' ? isOutsideRange(key) : isOutsideRange(`${key}-01`, last)}
                  onClick={() => {
                    if (precision === 'month') select(key)
                    else {
                      setVisibleMonth(calendarDate(year, index, 1))
                      focusCalendar.current = true
                      setView('day')
                    }
                  }}
                >Tháng {index + 1}</button>
              }) : Array.from({ length: lastYear - firstYear + 1 }, (_, index) => {
                const option = firstYear + index
                const key = String(option).padStart(4, '0')
                const monthPrecision = precision === 'month'
                return <button
                  key={key}
                  type="button"
                  className={`work-date-period${value.slice(0, 4) === key ? ' selected' : ''}`}
                  aria-pressed={value.slice(0, 4) === key}
                  disabled={isOutsideRange(`${key}-01${monthPrecision ? '' : '-01'}`, `${key}-12${monthPrecision ? '' : '-31'}`)}
                  onClick={() => {
                    setVisibleMonth(calendarDate(option, month, 1))
                    focusCalendar.current = true
                    setView('month')
                  }}
                >{option}</button>
              })}
            </div>
          )}
          <button type="button" className="work-date-today" disabled={isOutsideRange(today)} onClick={() => select(today)}>
            {precision === 'month' ? 'Tháng này' : 'Hôm nay'}
          </button>
        </div>,
        document.body,
      )}
      {fieldError && <small id={`${inputId}-error`} className="work-date-error" role="alert">{fieldError}</small>}
    </div>
  )
}
