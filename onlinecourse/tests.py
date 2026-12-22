from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse

from .models import Choice, Course, Enrollment, Question, Submission


class ExamSubmissionTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='learner',
            first_name='Learner',
            password='test-password',
        )
        self.other_user = user_model.objects.create_user(
            username='other',
            password='test-password',
        )
        self.course = Course.objects.create(
            name='Course',
            image='course_images/course.png',
            description='Test course',
        )
        self.other_course = Course.objects.create(
            name='Other course',
            image='course_images/other.png',
            description='Another test course',
        )
        self.enrollment = Enrollment.objects.create(
            user=self.user,
            course=self.course,
        )
        self.question = Question.objects.create(
            course=self.course,
            question_text='Select all correct answers',
            grade=60,
        )
        self.correct_choice = Choice.objects.create(
            question=self.question,
            choice_text='Correct',
            is_correct=True,
        )
        self.second_correct_choice = Choice.objects.create(
            question=self.question,
            choice_text='Also correct',
            is_correct=True,
        )
        self.incorrect_choice = Choice.objects.create(
            question=self.question,
            choice_text='Incorrect',
            is_correct=False,
        )
        self.submit_url = reverse(
            'onlinecourse:submit',
            args=(self.course.id,),
        )

    def test_submit_saves_selected_choices_and_redirects_to_results(self):
        self.client.force_login(self.user)

        response = self.client.post(
            self.submit_url,
            {
                f'choice_{self.correct_choice.id}': str(self.correct_choice.id),
                f'choice_{self.second_correct_choice.id}': str(
                    self.second_correct_choice.id
                ),
            },
        )

        submission = Submission.objects.get(enrollment=self.enrollment)
        self.assertRedirects(
            response,
            reverse(
                'onlinecourse:show_exam_result',
                args=(self.course.id, submission.id),
            ),
            fetch_redirect_response=False,
        )
        self.assertSetEqual(
            set(submission.choices.values_list('id', flat=True)),
            {self.correct_choice.id, self.second_correct_choice.id},
        )

    def test_submit_rejects_choices_from_another_course(self):
        self.client.force_login(self.user)
        foreign_question = Question.objects.create(
            course=self.other_course,
            question_text='Foreign question',
        )
        foreign_choice = Choice.objects.create(
            question=foreign_question,
            choice_text='Foreign choice',
            is_correct=True,
        )

        response = self.client.post(
            self.submit_url,
            {'choice_1': str(foreign_choice.id)},
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Submission.objects.exists())

    def test_submit_requires_course_enrollment(self):
        self.client.force_login(self.other_user)

        response = self.client.post(
            self.submit_url,
            {f'choice_{self.correct_choice.id}': str(self.correct_choice.id)},
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(Submission.objects.exists())

    def test_submit_rejects_malformed_choice_ids(self):
        self.client.force_login(self.user)

        response = self.client.post(
            self.submit_url,
            {'choice_1': 'not-an-id'},
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Submission.objects.exists())

    def test_submit_requires_login_and_post(self):
        response = self.client.post(self.submit_url)
        self.assertRedirects(
            response,
            f"{reverse('onlinecourse:login')}?next={self.submit_url}",
            fetch_redirect_response=False,
        )

        self.client.force_login(self.user)
        response = self.client.get(self.submit_url)
        self.assertEqual(response.status_code, 405)

    def test_course_detail_uses_the_requested_template_filename(self):
        response = self.client.get(
            reverse('onlinecourse:course_details', args=(self.course.id,))
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            'onlinecourse/course_details_bootstrap.html',
        )

    def test_result_score_requires_all_correct_choices_and_owns_submission(self):
        second_question = Question.objects.create(
            course=self.course,
            question_text='Another question',
            grade=40,
        )
        second_question_wrong_choice = Choice.objects.create(
            question=second_question,
            choice_text='Wrong',
            is_correct=False,
        )
        submission = Submission.objects.create(enrollment=self.enrollment)
        submission.choices.set(
            [
                self.correct_choice,
                self.second_correct_choice,
                second_question_wrong_choice,
            ]
        )
        result_url = reverse(
            'onlinecourse:show_exam_result',
            args=(self.course.id, submission.id),
        )

        self.client.force_login(self.user)
        response = self.client.get(result_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['grade'], 60)
        self.assertEqual(response.context['course'], self.course)
        self.assertSetEqual(
            response.context['selected_ids'],
            set(submission.choices.values_list('pk', flat=True)),
        )
        self.assertQuerySetEqual(
            response.context['choices'],
            submission.choices.all(),
            ordered=False,
        )

        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(result_url).status_code, 404)

    def test_passed_result_displays_congratulations_and_correct_answers(self):
        self.question.grade = 100
        self.question.save()
        submission = Submission.objects.create(enrollment=self.enrollment)
        submission.choices.set(
            [self.correct_choice, self.second_correct_choice]
        )
        result_url = reverse(
            'onlinecourse:show_exam_result',
            args=(self.course.id, submission.id),
        )
        self.client.force_login(self.user)

        response = self.client.get(result_url)

        self.assertContains(response, 'Congratulations, Learner!')
        self.assertContains(response, 'score 100/100')
        self.assertContains(response, 'Correct answer: Correct')
        self.assertContains(response, 'Incorrect')

    def test_failed_result_displays_wrong_and_unselected_answers(self):
        submission = Submission.objects.create(enrollment=self.enrollment)
        submission.choices.add(self.incorrect_choice)
        result_url = reverse(
            'onlinecourse:show_exam_result',
            args=(self.course.id, submission.id),
        )
        self.client.force_login(self.user)

        response = self.client.get(result_url)

        self.assertContains(response, 'Failed')
        self.assertContains(response, 'Sorry, Learner!')
        self.assertContains(response, 'score 0/100')
        self.assertContains(response, 'Not selected: Correct')
        self.assertContains(response, 'Wrong answer: Incorrect')
        self.assertContains(response, 'Re-test')
