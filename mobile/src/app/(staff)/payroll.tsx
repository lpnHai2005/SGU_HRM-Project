import { AppText as Text } from '@/components/app-icon';
import { Badge, Button, Card, Label, styles, usePalette } from '@/components/attendance-ui';
import { CalendarField } from '@/components/calendar-picker';
import { LoadingBar } from '@/components/loading-bar';
import { useResource } from '@/hooks/use-resource';
import { vietnamPeriod } from '@/services/attendance';
import type { Profile } from '@/services/staff';
import { useState } from 'react';
import { RefreshControl, ScrollView, View } from 'react-native';

type PayslipPeriod = { payroll_id: number; employee_id: number; salary_period: string; payment_status: string };
type AnnualPayroll = { salary_year: string | number; monthly_records: PayslipPeriod[] };
type PayItem = { item_name: string; item_code: string; amount: number };
type Payslip = {
  payroll_id: number;
  earnings: PayItem[];
  deductions: PayItem[];
  bhxh_benefits?: PayItem[];
  maternity_summary?: {
    maternity_leave_days: number;
    maternity_calendar_days: number;
    maternity_bhxh_benefit: number;
    maternity_company_support: number;
    bhxh_payout_mode: string;
    is_insurance_exempt: boolean;
  };
  summary: {
    gross_income: number;
    total_deductions: number;
    net_salary: number;
    payment_date: string | null;
  };
};

const currency = new Intl.NumberFormat('vi-VN', { style: 'currency', currency: 'VND' });

export default function PersonalPayroll() {
  const p = usePalette();
  const currentPeriod = vietnamPeriod();
  const [requestedPeriod, setRequestedPeriod] = useState<string>();
  const year = (requestedPeriod ?? currentPeriod).slice(0, 4);
  const profile = useResource<Profile>('/auth/me');
  const employeeId = profile.data?.employee_id;
  const periods = useResource<AnnualPayroll>(employeeId ? `/payrolls/employee/${employeeId}/annual?year=${year}` : null);
  const hasCurrentYear = String(periods.data?.salary_year) === year;
  const rows = (periods.data?.monthly_records || []).filter(row =>
    row.employee_id === employeeId &&
    row.salary_period.startsWith(`${year}-`) &&
    (row.payment_status === 'CONFIRMED' || row.payment_status === 'PAID'),
  ).sort((a, b) => b.salary_period.localeCompare(a.salary_period));
  const selected = requestedPeriod ? rows.find(row => row.salary_period === requestedPeriod) : rows[0];
  const visiblePeriod = requestedPeriod ?? selected?.salary_period ?? currentPeriod;
  const detail = useResource<Payslip>(selected ? `/payrolls/${selected.payroll_id}/payslip` : null);
  const slip = detail.data?.payroll_id === selected?.payroll_id ? detail.data : null;
  const error = profile.error || periods.error || (selected && detail.error);
  const loading = profile.loading || periods.loading || (!!selected && detail.loading);
  const reload = () => { profile.reload(); periods.reload(); detail.reload(); };

  return (
    <ScrollView
      style={{ backgroundColor: p.bg }}
      contentContainerStyle={styles.content}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={reload} />}
    >
      {!!employeeId && (
        <View style={{ gap: 8 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
            <Label muted>Chọn tháng lương</Label>
            {selected && <Badge label={selected.payment_status === 'PAID' ? 'Đã chi trả' : 'Đã phát hành'} variant={selected.payment_status === 'PAID' ? 'success' : 'info'} />}
          </View>
          <CalendarField label="Chọn tháng lương" hideLabel precision="month" value={visiblePeriod} onChange={setRequestedPeriod} inline />
        </View>
      )}
      <LoadingBar active={loading} label="Đang tải phiếu lương…" />
      {!!error && (
        <Card style={{ backgroundColor: p.dangerBg, borderColor: p.danger }}>
          <Text accessibilityRole="alert" style={{ color: p.dangerText }}>{error}</Text>
          <Button title="Thử lại" secondary onPress={reload} />
        </Card>
      )}
      {!loading && !error && hasCurrentYear && !selected && (
        <Card>
          <Label large>{requestedPeriod ? `Chưa có phiếu lương tháng ${visiblePeriod.split('-').reverse().join('/')}` : `Chưa có phiếu lương năm ${year}`}</Label>
          <Label muted>Phiếu lương sẽ xuất hiện sau khi được phát hành.</Label>
        </Card>
      )}
      {profile.data && !employeeId && <Label muted>Tài khoản chưa được liên kết với hồ sơ nhân viên.</Label>}
      {slip && !error && (
        <>
          <Card>
            <Label muted>Thực nhận</Label>
            <Text style={{ color: p.text, fontFamily: 'MonoBold', fontSize: 26 }}>{currency.format(slip.summary.net_salary)}</Text>
            {slip.summary.payment_date && <Label muted>Ngày chi trả {slip.summary.payment_date.split('-').reverse().join('/')}</Label>}
          </Card>
          <PaySection title="Tổng thu nhập" total={slip.summary.gross_income} items={slip.earnings} />
          <PaySection title="Tổng khấu trừ" total={slip.summary.total_deductions} items={slip.deductions} />
          {!!slip.bhxh_benefits?.length && (
            <PaySection
              title="Chế độ Thai sản BHXH (Miễn thuế TNCN)"
              total={slip.maternity_summary?.maternity_bhxh_benefit || 0}
              items={slip.bhxh_benefits}
            />
          )}
        </>
      )}
    </ScrollView>
  );
}

function PaySection({ title, total, items }: { title: string; total: number; items: PayItem[] }) {
  const p = usePalette();
  return (
    <Card>
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
        <Label large>{title}</Label>
        <Text style={{ color: p.text, fontFamily: 'MonoBold', fontSize: 15 }}>{currency.format(total)}</Text>
      </View>
      {items.map((item, index) => (
        <View key={`${item.item_code}-${index}`} style={{ flexDirection: 'row', gap: 12, paddingTop: 10, borderTopColor: p.line, borderTopWidth: 1 }}>
          <Text style={{ flex: 1, color: p.body, fontFamily: 'BeVietnam', fontSize: 13 }}>{item.item_name}</Text>
          <Text style={{ color: p.text, fontFamily: 'Mono', fontSize: 13 }}>{currency.format(item.amount)}</Text>
        </View>
      ))}
    </Card>
  );
}
