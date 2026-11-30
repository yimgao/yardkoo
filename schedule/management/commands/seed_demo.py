from django.core.management.base import BaseCommand
from django.db import transaction
from schedule.models import Account, ShiftTypeTime

# Shift-type times confirmed by the owner. Friday/Saturday Double ends at 23:00.
SHIFT_TIMES = {"early": ("11:30", "17:00", None), "late": ("17:00", "22:00", None), "full": ("12:00", "22:00", ("12:00", "23:00"))}


class Command(BaseCommand):
    help = "Create independent local demo accounts; never overwrite existing accounts."
    def handle(self,*args,**kwargs):
        for name,first,last,role in [("owner.demo","Morgan","Chen","Owner"),("manager.demo","Jamie","Park","Manager"),("alex.demo","Alex","Rivera","Employee"),("sam.demo","Sam","Lin","Employee")]:
            if not Account.objects.filter(username=name).exists():
                Account.objects.create_user(username=name,password="Yardkoo-demo-2026!",first_name=first,last_name=last,role=role)
                self.stdout.write(f"Created {name} ({role})")
            else: self.stdout.write(f"Kept existing {name}")
        with transaction.atomic():
            for kind,(start,end,fri_sat) in SHIFT_TIMES.items():
                if not ShiftTypeTime.objects.filter(kind=kind).exists():
                    ShiftTypeTime.objects.create(kind=kind,start=start,end=end,
                        fri_sat_start=fri_sat[0] if fri_sat else None, fri_sat_end=fri_sat[1] if fri_sat else None)
                    self.stdout.write(f"Created shift type {kind} {start}-{end}")
                else: self.stdout.write(f"Kept existing shift type {kind}")
