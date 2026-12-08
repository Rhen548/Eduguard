from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone
from .models import InterventionCase,StudentGuardianContact
from .sms_services import normalize_mobile


class CaseUpdateForm(forms.Form):
    version=forms.IntegerField(widget=forms.HiddenInput)
    status=forms.ChoiceField(choices=InterventionCase.Status.choices)
    assigned_to=forms.ModelChoiceField(queryset=get_user_model().objects.none(),required=False,label='Assigned Guidance Staff')
    follow_up_on=forms.DateField(required=False,widget=forms.DateInput(attrs={'type':'date'}))
    note=forms.CharField(max_length=2000,widget=forms.Textarea(attrs={'rows':4}),label='Action / follow-up note')
    resolution=forms.CharField(max_length=2000,required=False,widget=forms.Textarea(attrs={'rows':3}))
    def __init__(self,*args,case,principal=False,**kwargs):
        self.case=case;self.principal=principal
        super().__init__(*args,**kwargs)
        self.fields['assigned_to'].queryset=get_user_model().objects.filter(is_active=True,role='GUIDANCE')
        if not principal:self.fields.pop('assigned_to')
    def clean(self):
        data=super().clean()
        if data.get('status')=='RESOLVED' and not data.get('resolution','').strip():self.add_error('resolution','Record the reviewed resolution before closing the case.')
        if data.get('follow_up_on') and data['follow_up_on']<timezone.localdate() and data['follow_up_on']!=self.case.follow_up_on:
            self.add_error('follow_up_on','Choose today or a future follow-up date.')
        return data


class GuardianForm(forms.ModelForm):
    class Meta:
        model=StudentGuardianContact
        fields=['guardian_name','mobile','sms_consent']
        labels={'sms_consent':'Parent / guardian agreed to receive school SMS'}
    def clean_mobile(self):return normalize_mobile(self.cleaned_data['mobile'])
