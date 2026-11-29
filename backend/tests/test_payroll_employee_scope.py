"""Fast, DB-free checks for the new project/sales scope boundaries."""
import asyncio
import unittest

from fastapi import HTTPException

from app.api.v1.endpoints.payrolls import list_projects_with_allowances, list_sales_records, record_sales
from app.api.v1.endpoints.reports import get_payroll_fund_summary
from app.api.v1.endpoints.contracts import get_contract_stats, list_contracts
from app.schemas.schemas import SalesRecordCreate


class EmptyDb:
    async def execute(self, *_args, **_kwargs):
        raise AssertionError('A missing scope must be denied before querying data')


class Result:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None


class ScopedDb:
    def __init__(self):
        self.queries = []

    async def execute(self, statement, params):
        query = str(statement)
        self.queries.append((query, params))
        if 'SELECT * FROM projects' in query:
            return Result([{'project_id': 7, 'budget': 500000}])
        if 'SELECT COUNT(*)' in query:
            return Result([{'count': 1}])
        if 'FROM contracts c' in query:
            return Result([{'contract_id': 3, 'employee_id': 12}])
        return Result([{'project_member_id': 9, 'employee_id': 12}])


class Mission6ScopeTests(unittest.TestCase):
    def test_manager_without_store_cannot_read_payroll_fund(self):
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(get_payroll_fund_summary(period='2026-10', current_user={'roles': ['STORE_MANAGER'], 'store_id': None}, db=EmptyDb()))
        self.assertEqual(caught.exception.status_code, 403)

    def test_manager_payroll_fund_queries_use_assigned_store(self):
        db = ScopedDb()
        asyncio.run(get_payroll_fund_summary(period='2026-10', current_user={'roles': ['STORE_MANAGER'], 'store_id': 3}, db=db))
        self.assertEqual(len(db.queries), 2)
        for query, params in db.queries:
            self.assertIn('e.store_id = :store_id', query)
            self.assertEqual(params['store_id'], 3)

    def test_staff_contracts_are_limited_to_self(self):
        db = ScopedDb()
        contracts = asyncio.run(list_contracts(
            status=None, contract_type=None, employee_id=None, store_id=None,
            department_id=None, position_id=None, expiring_days=None, expired=False,
            search=None, page=1, page_size=20,
            current_user={'roles': ['EMPLOYEE'], 'employee_id': 12}, db=db))
        self.assertEqual(len(db.queries), 2)
        for query, params in db.queries:
            self.assertIn('c.employee_id = :user_employee_id', query)
            self.assertEqual(params['user_employee_id'], 12)
        self.assertEqual(contracts['data'], [{'contract_id': 3, 'employee_id': 12}])

    def test_branch_contract_stats_offer_only_distinct_scoped_filter_options(self):
        class ContractDb(ScopedDb):
            async def execute(self, statement, params):
                if 'SELECT DISTINCT' in str(statement):
                    self.queries.append((str(statement), params))
                    return Result([
                        {'department_id': 3, 'department_name': 'Sales', 'position_id': 4, 'position_name': 'Lead'},
                        {'department_id': 3, 'department_name': 'Sales', 'position_id': 5, 'position_name': 'Staff'},
                        {'department_id': None, 'department_name': None, 'position_id': 5, 'position_name': 'Staff'},
                    ])
                return await super().execute(statement, params)

        db = ContractDb()
        stats = asyncio.run(get_contract_stats(current_user={'roles': ['STORE_MANAGER'], 'store_id': 2}, db=db))
        self.assertEqual(stats['filter_options'], {
            'departments': [{'department_id': 3, 'department_name': 'Sales'}],
            'positions': [{'position_id': 4, 'position_name': 'Lead'}, {'position_id': 5, 'position_name': 'Staff'}],
        })
        for query, params in db.queries:
            self.assertIn('e.store_id = :user_store_id', query)
            self.assertEqual(params['user_store_id'], 2)

    def test_manager_without_store_cannot_read_contract_stats(self):
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(get_contract_stats(current_user={'roles': ['STORE_MANAGER']}, db=EmptyDb()))
        self.assertEqual(caught.exception.status_code, 403)

    def test_staff_project_queries_are_scoped_and_budget_hidden(self):
        db = ScopedDb()
        projects = asyncio.run(list_projects_with_allowances(current_user={'roles': ['EMPLOYEE'], 'employee_id': 12}, db=db))
        self.assertEqual(db.queries[0][1]['employee_id'], 12)
        self.assertIn('pm.employee_id = :employee_id', db.queries[0][0])
        self.assertIn('pm.employee_id = :employee_id', db.queries[1][0])
        self.assertIsNone(projects[0]['budget'])
        self.assertEqual(projects[0]['members'][0]['employee_id'], 12)

    def test_manager_without_store_cannot_list_projects(self):
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(list_projects_with_allowances(current_user={'roles': ['STORE_MANAGER'], 'store_id': None}, db=EmptyDb()))
        self.assertEqual(caught.exception.status_code, 403)

    def test_staff_without_employee_cannot_list_projects(self):
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(list_projects_with_allowances(current_user={'roles': ['EMPLOYEE'], 'employee_id': None}, db=EmptyDb()))
        self.assertEqual(caught.exception.status_code, 403)

    def test_manager_without_store_cannot_list_sales(self):
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(list_sales_records(period='2026-10', store_id=None, employee_id=None, current_user={'roles': ['STORE_MANAGER'], 'store_id': None}, db=EmptyDb()))
        self.assertEqual(caught.exception.status_code, 403)

    def test_manager_cannot_record_sales_for_another_store(self):
        request = SalesRecordCreate(employee_id=1, store_id=4, salary_period='2026-10', phone_revenue=100)
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(record_sales(req=request, current_user={'roles': ['STORE_MANAGER'], 'store_id': 3}, db=EmptyDb()))
        self.assertEqual(caught.exception.status_code, 403)


if __name__ == '__main__':
    unittest.main()
