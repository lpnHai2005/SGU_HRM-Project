"""Real SQL/API tests in temporary tables. Business data is never modified."""
import asyncio
from datetime import date, datetime
from unittest.mock import patch
from fastapi import FastAPI
from httpx import AsyncClient,ASGITransport
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import engine,get_db
from app.api.deps import get_current_user
from app.api.v1.endpoints import work_schedules,attendances,mobile_attendance,fixed_schedules
from app.core import fixed_schedule
from app.core.attendance import VIETNAM_TZ

async def main():
 async with engine.connect() as conn:
  tx=await conn.begin()
  try:
   for ddl in [
    "CREATE TEMP TABLE users(user_id int,employee_id int) ON COMMIT DROP",
    "CREATE TEMP TABLE user_roles(user_id int,role_id int) ON COMMIT DROP",
    "CREATE TEMP TABLE roles(role_id int,role_code text) ON COMMIT DROP",
    "CREATE TEMP TABLE employees(employee_id int PRIMARY KEY,store_id int,department_id int,full_name text,employee_code text DEFAULT 'TZ-TEST',employment_status text NOT NULL DEFAULT 'ACTIVE',position_id int DEFAULT 1) ON COMMIT DROP",
    "CREATE TEMP TABLE leave_types(leave_type_id int PRIMARY KEY,type_code text) ON COMMIT DROP",
    "CREATE TEMP TABLE leave_requests(employee_id int,leave_type_id int,status text,start_date date,end_date date) ON COMMIT DROP",
    "CREATE TEMP TABLE positions(position_id int,position_name text) ON COMMIT DROP",
    'CREATE TEMP TABLE stores(store_id int PRIMARY KEY,store_name text,is_active bool DEFAULT true) ON COMMIT DROP',
    'CREATE TEMP TABLE store_web_attendance_networks(store_id int,network cidr) ON COMMIT DROP',
    'CREATE TEMP TABLE work_shifts(shift_id int PRIMARY KEY,shift_name text,start_time time,end_time time,work_hours numeric,is_active bool) ON COMMIT DROP',
    'CREATE TEMP TABLE work_schedules(schedule_id bigserial PRIMARY KEY,employee_id int,store_id int,shift_id int,work_date date,notes text,starts_at timestamptz,ends_at timestamptz,cancelled_at timestamptz) ON COMMIT DROP',
    'CREATE TEMP TABLE work_schedule_audits(audit_id bigserial,schedule_id bigint,actor_id int,action text,reason text,old_values jsonb,new_values jsonb,created_at timestamptz DEFAULT now()) ON COMMIT DROP',
    "CREATE TEMP TABLE fixed_schedule_rules(rule_id bigserial PRIMARY KEY,employee_id int,store_id int,shift_id int,start_date date,notes text,created_by int,created_at timestamptz DEFAULT now(),stopped_at timestamptz,last_error text,weekdays varchar(50) DEFAULT '1,2,3,4,5,6',end_date date) ON COMMIT DROP",
    'CREATE TEMP TABLE fixed_schedule_audits(audit_id bigserial,rule_id bigint,actor_id int,action text,reason text,created_at timestamptz DEFAULT now()) ON COMMIT DROP',
    'ALTER TABLE work_schedules ADD COLUMN fixed_rule_id bigint',
    'CREATE TEMP TABLE attendances(LIKE public.attendances INCLUDING ALL) ON COMMIT DROP',
    'CREATE TEMP SEQUENCE schedule_test_attendance_ids',
    "ALTER TABLE pg_temp.attendances ALTER COLUMN attendance_id SET DEFAULT nextval('pg_temp.schedule_test_attendance_ids')",
    "INSERT INTO employees(employee_id,store_id,department_id,full_name) VALUES(1,1,10,'Staff A'),(2,2,20,'Staff B'),(4,1,10,'Staff Sunday')",
    "INSERT INTO positions VALUES(1,'Sales')",
    "INSERT INTO leave_types VALUES(1,'PHEP_NAM'),(6,'THOI_VIEC')",
    "INSERT INTO stores VALUES(1,'Store A'),(2,'Store B')",
    "INSERT INTO work_shifts VALUES(1,'Morning','08:00','12:00',4,true),(2,'Afternoon','13:00','17:00',4,true),(3,'Overlap','11:00','15:00',4,true),(4,'Night','22:00','06:00',8,true),(5,'Early','05:00','09:00',4,true),(6,'Adjacent','12:00','13:00',1,true),(7,'Inactive','18:00','20:00',2,false)"
   ]: await conn.execute(text(ddl))
   user={'user_id':1,'employee_id':99,'store_id':1,'roles':['HR_MANAGER']}
   app=FastAPI(); app.include_router(work_schedules.router,prefix='/work-schedules'); app.include_router(attendances.router,prefix='/attendances'); app.include_router(fixed_schedules.router,prefix='/fixed-schedules')
   async def db():
    async with AsyncSession(bind=conn,join_transaction_mode='create_savepoint') as session:
     try: yield session
     except Exception: await session.rollback(); raise
   app.dependency_overrides[get_db]=db
   app.dependency_overrides[get_current_user]=lambda:user
   def item(shift=1,day='2026-10-10',emp=1,store=1):
    return dict(employee_id=emp,store_id=store,shift_id=shift,work_date=day,reason='Integration test')
   async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test') as client:
    leave_fixture = await conn.begin_nested()
    try:
     await conn.execute(text("""INSERT INTO work_schedules
         (schedule_id,employee_id,store_id,shift_id,work_date) VALUES
         (101,1,1,1,'2026-10-10'),(102,1,1,2,'2026-10-10'),
         (103,1,1,1,'2026-10-11'),(104,2,2,1,'2026-10-10')"""))
     await conn.execute(text("""INSERT INTO leave_requests VALUES
         (1,1,'HR_APPROVED','2026-10-09','2026-10-10'),
         (1,1,'STORE_APPROVED','2026-10-11','2026-10-11'),
         (2,6,'HR_APPROVED','2026-10-10','2026-10-10')"""))
     response = await client.get('/work-schedules?day=2026-10-10&view=week')
     assert response.status_code == 200, response.text
     rows = response.json()
     assert {row['schedule_id']: row['approved_leave'] for row in rows} == {
         101: True, 102: True, 103: False, 104: False,
     }
     assert all(row['employee_code'] == 'TZ-TEST' for row in rows)
     await conn.execute(text("UPDATE leave_requests SET status='CANCELLED' WHERE leave_type_id=1"))
     response = await client.get('/work-schedules?day=2026-10-10')
     assert response.status_code == 200, response.text
     assert not any(row['approved_leave'] for row in response.json())
    finally:
     await leave_fixture.rollback()
    print('PASS: Approved leave flags all assigned shifts on the covered day and clears when the leave is cancelled.')
    async def create(data,status=201):
     r=await client.post('/work-schedules',json=data); assert r.status_code==status,r.text
     return r.json()
    user['employee_id']=1
    await create(item(),403)
    user['employee_id']=99
    await conn.execute(text("INSERT INTO roles VALUES(1,'HR_MANAGER')"))
    await conn.execute(text('INSERT INTO users VALUES(2,2)'))
    await conn.execute(text('INSERT INTO user_roles VALUES(2,1)'))
    await create(item(emp=2,store=2),403)
    user['roles']=['ADMIN']
    hr_schedule=await create(item(day='2026-12-01',emp=2,store=2))
    assert (await client.post(f"/work-schedules/{hr_schedule['schedule_id']}/cancel",json={'reason':'Policy test cleanup'})).status_code==200
    await conn.execute(text('DELETE FROM pg_temp.user_roles'))
    user['roles']=['HR_MANAGER']
    first=await create(item()); second=await create(item(2)); await create(item(6))
    user['employee_id']=1
    assert (await client.put(f"/work-schedules/{first['schedule_id']}",json=item())).status_code==403
    assert (await client.post(f"/work-schedules/{first['schedule_id']}/cancel",json={'reason':'Self cancel rejected'})).status_code==403
    user['employee_id']=99
    await create(item(),409); await create(item(3),409); await create(item(7),422)
    await create(item(4,'2026-10-11')); await create(item(5,'2026-10-12'),409)
    before=(await conn.execute(text('SELECT count(*) FROM pg_temp.work_schedules'))).scalar_one()
    r=await client.post('/work-schedules/batch',json={'assignments':[item(1,'2026-10-15'),item(3,'2026-10-15')]})
    assert r.status_code==409,r.text
    assert (await conn.execute(text('SELECT count(*) FROM pg_temp.work_schedules'))).scalar_one()==before
    await create(item(emp=2,store=2))
    user.update(employee_id=1,roles=['EMPLOYEE'])
    assert len((await client.get('/work-schedules?day=2026-10-10')).json())==3
    assert (await client.get('/work-schedules?day=2026-10-10&employee_id=2')).json()==[]
    await create(item(1,'2026-10-20'),403)
    user['roles']=['STORE_MANAGER']; await create(item(1,'2026-10-20',2,2),403); await create(item(1,'2026-10-20',1,2),403)
    user.update(employee_id=99,roles=['HR_MANAGER'])
    assert len((await client.get('/work-schedules?day=2026-10-10&department_id=20')).json())==1
    assert len((await client.get('/work-schedules?day=2026-10-10&view=month&store_id=1')).json())==4
    week_rows=(await client.get('/work-schedules?day=2026-10-10&view=week&store_id=1')).json()
    assert len(week_rows)==4,week_rows  # API week includes Sunday; UI may hide it by default.
    for employment_status in ['ON_LEAVE','RESIGNED']:
     await conn.execute(text('UPDATE employees SET employment_status=:status WHERE employee_id=1'),{'status':employment_status})
     assert (await client.post('/work-schedules',json=item(1,'2026-10-30'))).status_code==409
     assert (await client.put(f"/work-schedules/{second['schedule_id']}",json=item(2,'2026-10-13'))).status_code==409
     await conn.execute(text("UPDATE employees SET employment_status='ACTIVE' WHERE employee_id=1"))
    assert (await client.get('/work-schedules?day=2026-10-10&date_from=2026-10-11')).status_code==422
    assert (await client.get('/work-schedules?day=2026-10-10&date_from=2026-10-11&date_to=2026-10-10')).status_code==422
    updated=await client.put(f"/work-schedules/{second['schedule_id']}",json=item(2,'2026-10-13'))
    assert updated.status_code==200,updated.text
    assert (await client.put(f"/work-schedules/{second['schedule_id']}",json=item(3))).status_code==409
    with patch.object(attendances,'local_now',return_value=datetime(2026,10,10,8,tzinfo=VIETNAM_TZ)):
     user.update(employee_id=1,roles=['EMPLOYEE'])
     r=await client.post('/attendances/check-in',json={'shift_id':1}); assert r.status_code==201,r.text
     snapshot=r.json()['attendance_context']; assert snapshot['planned']['schedule_id']==first['schedule_id']
     user.update(employee_id=99,roles=['HR_MANAGER'])
    assert (await client.put(f"/work-schedules/{first['schedule_id']}",json=item(2))).status_code==409
    r=await client.post(f"/work-schedules/{first['schedule_id']}/cancel",json={'reason':'Cancelled after record'})
    assert r.status_code==200,r.text
    assert (await client.post(f"/work-schedules/{first['schedule_id']}/cancel",json={'reason':'Repeat cancel'})).status_code==409
    stored=(await conn.execute(text('SELECT attendance_context FROM pg_temp.attendances'))).scalar_one(); assert stored==snapshot
    report=await client.get('/work-schedules/reconciliation?day=2026-10-10'); assert report.status_code==200,report.text
    linked=[s for s in report.json()['schedules'] if s['schedule_id']==first['schedule_id']][0]
    assert linked['reconciliation_state']=='CANCELLED' and len(linked['actual_sessions'])==1
    audits=(await client.get(f"/work-schedules/{first['schedule_id']}/audit")).json()
    assert [a['action'] for a in audits]==['CREATE','CANCEL']
    await conn.execute(text("INSERT INTO pg_temp.attendances(employee_id,store_id,shift_id,work_date,status) VALUES(1,1,1,'2026-10-10','NORMAL')"))
    report=(await client.get('/work-schedules/reconciliation?day=2026-10-10')).json()
    assert len(report['unlinked_attendances'])==1
    assert report['unlinked_attendances'][0]['schedule_status']=='LEGACY_UNKNOWN'
    user.update(employee_id=1,roles=['EMPLOYEE'])
    assert (await client.get('/attendances/shift-schedules?work_date=2026-10-10&store_id=2')).json()==[]
    assert (await client.get('/work-schedules/reconciliation?day=2026-10-10&employee_id=2')).json()=={'schedules':[],'unlinked_attendances':[]}
    # Cancelled assignments do not authorize mobile check-in.
    with patch.object(attendances,'local_now',return_value=datetime(2026,10,10,8,tzinfo=VIETNAM_TZ)):
     async with AsyncSession(bind=conn,join_transaction_mode='create_savepoint') as session:
      try: await mobile_attendance.require_assigned_shift(session,user,1)
      except Exception as exc: assert getattr(exc,'status_code',None)==409
      else: raise AssertionError('Cancelled schedule accepted')
    user.update(employee_id=99,roles=['HR_MANAGER'])
    afternoon=await create(item(2,emp=2,store=2))
    user.update(employee_id=2,store_id=2,roles=['EMPLOYEE'])
    with patch.object(attendances,'local_now',return_value=datetime(2026,10,10,14,tzinfo=VIETNAM_TZ)):
     ambiguous=await client.post('/attendances/check-in',json={'shift_id':3})
     assert ambiguous.status_code==409,ambiguous.text
     matched=await client.post('/attendances/check-in',json={'shift_id':2})
     assert matched.status_code==201,matched.text
     assert matched.json()['attendance_context']['planned']['schedule_id']==afternoon['schedule_id']
    # Fixed rule is a separate opt-in; the existing daily flow above is unchanged.
     await conn.execute(text("INSERT INTO employees(employee_id,store_id,department_id,full_name) VALUES(3,1,10,'Fixed staff')"))
    command=dict(employee_id=3,store_id=1,shift_id=1,work_date='2026-10-18')
    assert (await client.post('/fixed-schedules',json=command)).status_code==403
    user.update(employee_id=1,store_id=1,roles=['STORE_MANAGER'])
    assert (await client.post('/fixed-schedules',json=dict(command,store_id=2))).status_code==403
    with patch.object(fixed_schedule,'HORIZON_DAYS',8), patch.object(fixed_schedule,'local_now',return_value=datetime(2026,10,10,tzinfo=VIETNAM_TZ)), patch.object(fixed_schedules,'local_now',return_value=datetime(2026,10,10,tzinfo=VIETNAM_TZ)):
     await conn.execute(text("UPDATE employees SET employment_status='ON_LEAVE' WHERE employee_id=3"))
     assert (await client.post('/fixed-schedules',json=command)).status_code==409
     await conn.execute(text("UPDATE employees SET employment_status='ACTIVE' WHERE employee_id=3"))
     made=await client.post('/fixed-schedules',json=command); assert made.status_code==201,made.text
     rule_id=made.json()['rule_id']; assert made.json()['created_count']==6
     rows=(await conn.execute(text('SELECT * FROM pg_temp.work_schedules WHERE fixed_rule_id=:id ORDER BY work_date'),{'id':rule_id})).mappings().all()
     assert all(r['work_date'].weekday()!=6 for r in rows)
     assert all(r['notes']==made.json()['notes'] for r in rows)
     move=await client.put(f"/work-schedules/{rows[0]['schedule_id']}",json=item(1,'2026-10-26',3,1))
     assert move.status_code==422,move.text
     assert (await client.post('/fixed-schedules',json=command)).status_code==409
     # Cancel one occurrence and refresh: cancelled day is not recreated.
     assert (await client.post(f"/work-schedules/{rows[0]['schedule_id']}/cancel",json={'reason':'Day off'})).status_code==200
     async with AsyncSession(bind=conn,join_transaction_mode='create_savepoint') as session:
      rule=(await session.execute(text('SELECT * FROM fixed_schedule_rules WHERE rule_id=:id'),{'id':rule_id})).mappings().one()
      assert await fixed_schedule.materialize(session,rule,user)==0
      await session.commit()
     with patch.object(fixed_schedule,'local_now',return_value=datetime(2026,10,19,tzinfo=VIETNAM_TZ)):
      async with AsyncSession(bind=conn,join_transaction_mode='create_savepoint') as session:
       assert await fixed_schedule.materialize(session,rule,user)==1
       assert await fixed_schedule.materialize(session,rule,user)==0
       await session.commit()
     # The rule still generates new work days a year later: 90 is a rolling
     # materialization window, never an expiry date for the recurring rule.
     with patch.object(fixed_schedule,'local_now',return_value=datetime(2027,10,19,tzinfo=VIETNAM_TZ)):
      async with AsyncSession(bind=conn,join_transaction_mode='create_savepoint') as session:
       assert await fixed_schedule.materialize(session,rule,user)>0
       assert await fixed_schedule.materialize(session,rule,user)==0
       await session.commit()
     # Future attendance snapshot survives stopping the rule.
     await conn.execute(text("INSERT INTO pg_temp.attendances(employee_id,store_id,shift_id,work_date,status,attendance_context) VALUES(3,1,1,:day,'NORMAL',jsonb_build_object('planned',jsonb_build_object('schedule_id',CAST(:sid AS bigint))))"),{'day':rows[1]['work_date'],'sid':rows[1]['schedule_id']})
     stopped=await client.post(f'/fixed-schedules/{rule_id}/stop',json={'reason':'Manager stops recurring shift'})
     assert stopped.status_code==200,stopped.text
     remaining=(await conn.execute(text('SELECT schedule_id FROM pg_temp.work_schedules WHERE fixed_rule_id=:id AND cancelled_at IS NULL'),{'id':rule_id})).scalars().all()
     assert remaining==[rows[1]['schedule_id']],remaining
     assert (await client.get('/fixed-schedules?employee_id=3')).json()==[]
     # Conflicting initial materialization rolls back the rule and all its days.
     conflict=await client.post('/fixed-schedules',json=command)
     assert conflict.status_code==409,conflict.text
     assert (await conn.execute(text('SELECT count(*) FROM pg_temp.fixed_schedule_rules WHERE stopped_at IS NULL'))).scalar_one()==0
     assert (await conn.execute(text('SELECT count(*) FROM pg_temp.fixed_schedule_audits'))).scalar_one()==2
    with patch.object(fixed_schedule,'local_now',return_value=datetime(2026,10,10,tzinfo=VIETNAM_TZ)), patch.object(fixed_schedules,'local_now',return_value=datetime(2026,10,10,tzinfo=VIETNAM_TZ)):
     sunday=await client.post('/fixed-schedules',json=dict(employee_id=4,store_id=1,shift_id=1,work_date='2026-10-18',weekdays='7',notes='Sunday shift'))
     assert sunday.status_code==201,sunday.text
     sid=sunday.json()['rule_id']
     dates=(await conn.execute(text('SELECT work_date FROM pg_temp.work_schedules WHERE fixed_rule_id=:id ORDER BY work_date'),{'id':sid})).scalars().all()
     assert dates and all(day.weekday()==6 for day in dates)
     first=(await conn.execute(text('SELECT schedule_id FROM pg_temp.work_schedules WHERE fixed_rule_id=:id AND work_date=:day'),{'id':sid,'day':date(2026,10,18)})).scalar_one()
     assert (await client.post(f'/work-schedules/{first}/cancel',json={'reason':'Sunday exception'})).status_code==200
     edited=await client.put(f'/fixed-schedules/{sid}',json=dict(effective_date='2026-10-18',shift_id=2,weekdays='7',notes='New Sunday shift',reason='Future shift change'))
     assert edited.status_code==200,edited.text
     exception=(await conn.execute(text('SELECT cancelled_at FROM pg_temp.work_schedules WHERE schedule_id=:id'),{'id':first})).scalar_one()
     assert exception is not None
     changed=(await conn.execute(text('SELECT shift_id FROM pg_temp.work_schedules WHERE fixed_rule_id=:id AND work_date=:day'),{'id':sid,'day':date(2026,10,25)})).scalar_one()
     assert changed==2
     stopped=await client.post(f'/fixed-schedules/{sid}/stop',json={'reason':'Stop from November','effective_date':'2026-11-01'})
     assert stopped.status_code==200,stopped.text
     assert (await conn.execute(text('SELECT end_date FROM pg_temp.fixed_schedule_rules WHERE rule_id=:id'),{'id':sid})).scalar_one().isoformat()=='2026-10-31'
     assert (await conn.execute(text('SELECT stopped_at FROM pg_temp.fixed_schedule_rules WHERE rule_id=:id'),{'id':sid})).scalar_one() is not None
     future=(await conn.execute(text('SELECT count(*) FROM pg_temp.work_schedules WHERE fixed_rule_id=:id AND work_date>=:day AND cancelled_at IS NULL'),{'id':sid,'day':date(2026,11,1)})).scalar_one()
     assert future==0
     replacement=await client.post('/fixed-schedules',json=dict(employee_id=4,store_id=1,shift_id=1,work_date='2026-11-01',weekdays='7',notes='Replacement Sunday shift'))
     assert replacement.status_code==201,replacement.text
    print('PASS: Sunday recurrence, future rule edit, cancelled-day exception and effective stop.')
    print('PASS: fixed Monday-Saturday recurrence, Sunday exclusion, RBAC, duplicate rejection, idempotent refresh, stop preserving attendance, atomic conflict rollback.')
   print('PASS: multiple shifts, duplicate/overlap/overnight/adjacency, inactive shift, atomic batch, RBAC, filters, edit/cancel/audit, attendance snapshot and reconciliation.')
  finally: await tx.rollback()
 await engine.dispose()

if __name__=='__main__': asyncio.run(main())
