"""نقشه‌ی URL فضای شخصی — `/personal/` + `/personal/api/...`.

تسک‌های شخصی done/حذف/تاریخ/تایمر/ویرایش از همان `tasks/api.py` می‌آیند (reuse)؛
اینجا فقط ساخت/جابه‌جایی + عادت/هدف.
"""
from django.urls import path

from . import api, views, board

app_name = 'personal'

urlpatterns = [
    path('api/board/', board.board, name='board'),
    path('api/board/order/', board.order, name='board_order'),
    path('api/columns/', board.columns, name='board_columns'),
    path('api/capture/', board.capture, name='capture'),
    path('', views.PersonalDashboardView.as_view(), name='index'),
    path('api/tasks/', api.ptask_add, name='ptask_add'),
    path('api/tasks/reorder/', api.ptask_reorder, name='ptask_reorder'),
    path('api/tasks/<int:pk>/plan/', api.ptask_plan, name='ptask_plan'),
    path('api/tasks/<int:pk>/move/', api.ptask_move, name='ptask_move'),
    path('api/tasks/<int:pk>/next-week/', api.ptask_next_week, name='ptask_next_week'),
    path('api/tasks/<int:pk>/done/', api.ptask_done, name='ptask_done'),
    path('api/tasks/<int:pk>/goal/', api.task_goal, name='task_goal'),
    path('api/habits/', api.habit_add, name='habit_add'),
    path('api/habits/<int:pk>/', api.habit_detail, name='habit_detail'),
    path('api/habits/toggle/', api.habit_toggle, name='habit_toggle'),
    path('api/goals/', api.goal_add, name='goal_add'),
    path('api/goals/<int:pk>/', api.goal_detail, name='goal_detail'),
    path('api/goals/<int:pk>/add-task/', api.goal_add_task, name='goal_add_task'),
    path('api/goals/<int:pk>/reorder/', api.goal_reorder, name='goal_reorder'),
    path('api/notes/', api.note_add, name='note_add'),
    path('api/notes/<int:pk>/', api.note_edit, name='note_edit'),
]
