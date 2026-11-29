def migrate(cr, version):
    # Seed newly editable salary inputs without changing contractual totals or history.
    cr.execute("""
        UPDATE manpower_pricing_worksheet w
           SET food_input = CASE WHEN c.code = 'PH' THEN 300 ELSE 200 END,
               basic_input = w.gross_input - CASE WHEN c.code = 'PH' THEN 300 ELSE 200 END
                   - COALESCE(w.housing,0) - COALESCE(w.transport,0)
                   - COALESCE(w.overtime,0) - COALESCE(w.hard_work,0) - COALESCE(w.other,0)
          FROM res_country c
         WHERE w.country_id = c.id AND w.salary_mode = 'gross'
    """)
